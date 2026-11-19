// The grid of inputs for an event's twelve editable fields, shared by the edit page and
// the add page. `values` holds the input strings keyed by field name (see
// eventFields.js). The edit page passes `edited` (names with an override, drawn
// differently) and `notes` (a line under a field, "was: ..." there).
import { categoryLabel } from '../../format.js'
import { CATEGORIES, FIELDS } from './eventFields.js'

export default function EventFields({ values, onChange, edited = [], notes = {}, disabled = false }) {
  const set = (name) => (e) => onChange({ ...values, [name]: e.target.value })

  return (
    <div className="form-grid">
      {FIELDS.map((field) => {
        const id = `field-${field.name}`
        const common = {
          id,
          value: values[field.name] ?? '',
          onChange: set(field.name),
          disabled,
          required: field.required,
        }
        let input
        if (field.kind === 'textarea') {
          input = <textarea {...common} rows={5} />
        } else if (field.kind === 'category') {
          input = (
            <select {...common}>
              <option value="">None</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {categoryLabel(c)}
                </option>
              ))}
            </select>
          )
        } else if (field.kind === 'datetime') {
          input = <input {...common} type="datetime-local" />
        } else if (field.kind === 'number') {
          input = <input {...common} type="number" step="any" min={field.min} max={field.max} />
        } else {
          input = <input {...common} type={field.kind === 'url' ? 'url' : 'text'} />
        }

        const classes = ['field']
        if (field.kind === 'textarea') classes.push('field-wide')
        if (edited.includes(field.name)) classes.push('field-edited')
        return (
          <div key={field.name} className={classes.join(' ')}>
            <label htmlFor={id}>
              {field.label}
              {field.required && ' *'}
            </label>
            {input}
            {notes[field.name]}
          </div>
        )
      })}
    </div>
  )
}
