THINGS TO FIX NOW 

IMPORTANT: CREATE A SEPARATE COMMIT FOR EACH MAJOR FEATURE; CHECK OFF FEATURES AS THEY'RE COMPLETED, DON'T DELETE THEM. UPDATE CLAUDE.MD AS NEEDED

- [ ] Create an entirely different view for multi-day events. Multi-day events should no longer be treated as individual cards on the normal Discoveer page. On the normal event view, add a button that gives a drop-down list of the multi-day events on that day. This is a brief list (possibly scrollable, if the list is too long) that does not detract from the rest of the actual event cards.
- [ ] Add a Search Bar to search for events by keyword. The results that come up should also have an option date view.
- [ ] Create a button at the top to filter by tags. A user should be able to either select "recommended tags" (tags the user might be interested in), or type for a tag to add to the search (tag names come up as they type).
- [ ] For all preview cards, regardless of whether it's on the "Discover" or "My List" screen, should have cleaner indicators for "Must Go" or "Maybe Going" - they shouldn't merely be tags; possibly mark them as icons.
- [ ] All events should also have a button for "I'm Interested" - not necessarily commited to "Must Go" or "Maybe Going" but a way to express to the algorithm that they want to see more of these types of events in the future. The logic for this algorithm will added later.
- [x] Images aren't being framed correctly in cards. Render them as squares instead
- [x] There's currently an "add to Google Calendar" option, but there should also be an option to add to an Outlook or iOS calendar.
- [x] Headers like "Discover" or "My List" regenerate when sorting or opening a card. These shouldn't regenerate - keep them smooth throughout.
- [ ] Ensure smooth animations throughout.

IGNORE EVERYTHING BELOW THIS TEXT - CONSIDERATIONS FOR LATER
- Create onboarding - select interests (e.g., tech, art, etc.). ALSO, users should be able to select their interests through a settings page at any time.
- Create a settings page: be able to change interests, change app theme (light vs dark mode)
- Create logic for recommending events based on what users are interested in, not interested in, or selected "must go" or "maybe going" for.
- On the "My List" page, there should be a button that users can press to see past events. While "Must Go" or "Maybe Going" won't be able to be changed, they can still choose whether they found the event interesting or not interesting to influence the algorithm.
- A way to identify or clarify whether someone is a Harvard student - that way the system knows whether to suggest Harvard-only events (same w/ other schools)
- Calendar integration
- Sub-types of multi-day events: multi-month long exhibits vs. couple-day/week-long festivals or showcases
- Find cheapest maps API so that users can actually see where events are located
- Search features should exist for "My List" as well
- Suggest events by location. First contingent on pulling data from more sources. Add a way to change university affiliation from settings.
