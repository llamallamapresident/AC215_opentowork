"""The manifests, checked without a cluster (.github/workflows/k8s.yml).

What a typo in k8s/ would otherwise only show on deploy day: a manifest that does not
parse, an object outside the namespace, a container with no resource requests (GKE
Autopilot bills by them and the autoscaler divides by them), an image deploy-gke.sh
would not point at Artifact Registry, an autoscaler fighting `kubectl apply` over the
replica count, and, the one k8s/README.md warns about at length, a backend route the
Ingress does not send to the backend (it then answers with the frontend's index.html)
or the ingest route exposed to the internet.
"""
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
K8S = ROOT / "k8s"
MANIFESTS = sorted(K8S.glob("*.yaml"))
OPTIONAL = sorted((K8S / "optional").glob("*.yaml"))
NAMESPACE = "yardbird"
# Images used as they are, pinned by tag: everything else must be ours (yardbird/<name>:dev).
PUBLIC_IMAGES = re.compile(r"^(pgvector/pgvector|cloudflare/cloudflared):[\w.-]+$")
WORKLOADS = {"Deployment", "StatefulSet", "CronJob"}


def objects(paths=MANIFESTS + OPTIONAL):
    for path in paths:
        for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if doc:
                yield path, doc


def pod_spec(obj):
    if obj["kind"] == "CronJob":
        return obj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    return obj["spec"]["template"]["spec"]


def containers(obj):
    spec = pod_spec(obj)
    return spec.get("initContainers", []) + spec["containers"]


def by_kind(kind):
    return {obj["metadata"]["name"]: obj for _, obj in objects() if obj["kind"] == kind}


def test_every_manifest_parses_and_names_its_object():
    seen = list(objects())
    assert len(seen) > 15
    for path, obj in seen:
        assert {"apiVersion", "kind", "metadata"} <= set(obj), path
        assert obj["metadata"].get("name"), path


def test_everything_lives_in_the_namespace():
    for path, obj in objects():
        if obj["kind"] != "Namespace":
            assert obj["metadata"].get("namespace") == NAMESPACE, f"{path.name}: {obj['kind']} {obj['metadata']['name']}"


def test_every_container_requests_cpu_and_memory():
    for path, obj in objects():
        if obj["kind"] in WORKLOADS:
            for c in containers(obj):
                requests = (c.get("resources") or {}).get("requests") or {}
                assert {"cpu", "memory"} <= set(requests), f"{path.name}: {c['name']}"


def test_images_are_ours_or_pinned_public_ones():
    for path, obj in objects():
        if obj["kind"] in WORKLOADS:
            for c in containers(obj):
                image = c["image"]
                assert re.fullmatch(r"yardbird/[a-z-]+:dev", image) or PUBLIC_IMAGES.match(image), \
                    f"{path.name}: {c['name']} uses {image}"


def test_deploy_script_points_every_image_at_the_registry():
    """The substitutions `deploy-gke.sh apply` makes, run on every manifest."""
    registry, tag = "us-central1-docker.pkg.dev/proj/yardbird", "abc1234"
    for path in MANIFESTS:
        text = path.read_text(encoding="utf-8")
        text = text.replace("image: yardbird/", f"image: {registry}/")
        text = re.sub(rf"(image: {re.escape(registry)}/[a-z-]*):dev", rf"\g<1>:{tag}", text)
        assert "yardbird/" not in re.sub(r"^\s*#.*$", "", text, flags=re.M).replace(f"{registry}/", ""), path.name
        for line in text.splitlines():
            if line.strip().startswith("image:") and registry in line:
                assert line.strip().endswith(f":{tag}"), f"{path.name}: {line.strip()}"


def test_the_autoscaler_owns_the_backends_replica_count():
    hpa = by_kind("HorizontalPodAutoscaler")["backend"]
    target = hpa["spec"]["scaleTargetRef"]
    deployment = by_kind("Deployment")[target["name"]]
    assert target["kind"] == "Deployment"
    # With `replicas` in the manifest, every deploy's `kubectl apply` would reset a
    # scaled-out backend to that number and the autoscaler would scale it back up.
    assert "replicas" not in deployment["spec"]
    assert 1 <= hpa["spec"]["minReplicas"] < hpa["spec"]["maxReplicas"]
    cpu = hpa["spec"]["metrics"][0]["resource"]
    assert cpu["name"] == "cpu" and 0 < cpu["target"]["averageUtilization"] <= 100
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert "cpu" in container["resources"]["requests"]  # utilization is a share of this


def test_a_deploy_never_takes_the_last_backend_pod_away():
    rolling = by_kind("Deployment")["backend"]["spec"]["strategy"]["rollingUpdate"]
    assert rolling["maxUnavailable"] == 0 and rolling["maxSurge"] >= 1


def ingress_paths():
    ingress = by_kind("Ingress")["yardbird"]
    return {p["path"]: p["backend"]["service"]["name"]
            for rule in ingress["spec"]["rules"] for p in rule["http"]["paths"]}


def test_the_ingress_routes_every_public_api_prefix_to_the_backend():
    spec = yaml.safe_load((ROOT / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
    prefixes = {"/" + path.strip("/").split("/")[0] for path in spec["paths"]}
    routed = ingress_paths()
    missing = sorted(p for p in prefixes - {"/api"} if routed.get(p) != "backend")
    assert not missing, f"backend routes the Ingress sends to the frontend instead: {missing}"
    assert routed.get("/") == "frontend"


def test_ingest_is_never_routed_publicly():
    # POST /api/v1/events/ingest takes no credential: it is reachable only inside the cluster.
    assert not any(path == "/api" or path.startswith("/api/") for path in ingress_paths())


@pytest.mark.parametrize("script", ["deploy-gke.sh", "load/scale-demo.sh"])
def test_the_shell_scripts_parse(script):
    subprocess.run(["bash", "-n", str(K8S / script)], check=True)


def test_the_deploy_script_documents_every_command():
    text = (K8S / "deploy-gke.sh").read_text(encoding="utf-8")
    commands = set(re.findall(r"^([a-z-]+)\)$", text, flags=re.M))
    usage = text.split("set -euo pipefail")[0]
    assert {"build", "apply", "rollout", "domain", "github-iam", "cluster", "destroy"} <= commands
    for command in commands:
        assert f"deploy-gke.sh {command}" in usage, f"{command} is missing from the usage at the top"


def test_apply_puts_the_static_ip_on_the_ingress_before_creating_it():
    """GKE takes the reserved address only when it creates the load balancer, so
    `deploy-gke.sh apply` inserts the annotation after the ingress-class line; if that
    line changed, the insertion would silently do nothing and a fresh cluster would come
    up on an ephemeral IP (as it did on 2026-12-10)."""
    text = (K8S / "deploy-gke.sh").read_text(encoding="utf-8")
    apply = re.search(r"^apply\)$(.*?)^\s*;;$", text, flags=re.M | re.S).group(1)
    assert "global-static-ip-name" in apply
    assert apply.index("global-static-ip-name") < apply.index('kubectl apply -f "$tmp/"')
    program = ('{ print } /^    kubernetes\\.io\\/ingress\\.class: gce$/ '
               '{ print "    kubernetes.io/ingress.global-static-ip-name: " ip }')
    out = subprocess.run(["awk", "-v", "ip=yardbird-ip", program, str(K8S / "60-ingress.yaml")],
                         check=True, capture_output=True, text=True).stdout
    ingress = next(d for d in yaml.safe_load_all(out) if d and d["kind"] == "Ingress")
    assert ingress["metadata"]["annotations"]["kubernetes.io/ingress.global-static-ip-name"] == "yardbird-ip"


def test_the_deploy_settings_keep_the_static_ip():
    """k8s/deploy-settings.env outlives the cluster; deploy-gke.sh reads KEY=value lines."""
    settings = dict(line.split("=", 1) for line in (K8S / "deploy-settings.env").read_text().splitlines()
                    if line and not line.startswith("#"))
    assert set(settings) == {"STATIC_IP_NAME", "DOMAIN"}
    assert settings["STATIC_IP_NAME"] == "yardbird-ip"
    assert re.fullmatch(r"([a-z0-9-]+\.)+[a-z]{2,}|", settings["DOMAIN"])  # a hostname, or empty


def test_the_ingress_serves_every_certificate_the_domain_asks_for():
    """www.<domain> resolves to the site too: without a certificate naming it, a browser
    there got the bare name's certificate and a privacy warning (2026-12-10)."""
    certs = {obj["metadata"]["name"]: obj["spec"]["domains"]
             for _, obj in objects(OPTIONAL) if obj["kind"] == "ManagedCertificate"}
    assert sorted(d for domains in certs.values() for d in domains) == ["DOMAIN_NAME", "www.DOMAIN_NAME"]
    annotated = re.search(r'"networking\.gke\.io/managed-certificates=([\w,-]+)"',
                          (K8S / "deploy-gke.sh").read_text()).group(1)
    assert set(annotated.split(",")) == set(certs)


def test_the_autoscaler_never_moves_the_database():
    """One Postgres pod: an eviction for a node scale-down is an outage (2026-12-10)."""
    template = by_kind("StatefulSet")["postgres"]["spec"]["template"]["metadata"]
    assert template["annotations"]["cluster-autoscaler.kubernetes.io/safe-to-evict"] == "false"
