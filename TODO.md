THINGS TO FIX NOW 

IMPORTANT: CREATE A SEPARATE COMMIT FOR EACH MAJOR FEATURE; CHECK OFF FEATURES AS THEY'RE COMPLETED, DON'T DELETE THEM. UPDATE CLAUDE.MD AS NEEDED


IGNORE EVERYTHING BELOW THIS TEXT - CONSIDERATIONS FOR LATER
- Change mail logos to official ones
- After clicking "Not for me" - the other buttons should be available to press, thus deselecting the Not for me buttron
- Create onboarding - select interests (e.g., tech, art, etc.). ALSO, users should be able to select their interests through a settings page at any time.
- Find cheapest maps API so that users can actually visually see where events are located
- Create a settings page: be able to change interests, change app theme (light vs dark mode)
- The "multi-day" button at the top of the discover page (next to the search bar) can be removed, since there is already a tab for that at the top. 
- Create logic for recommending events based on what users are interested in, not interested in, or selected "must go" or "maybe going" for.
- Some tags should be subnested under others: e.g., "computer science" and "data science" should be nested under "tech"
- On the "My List" page, there should be a button that users can press to see past events. While "Must Go" or "Maybe Going" won't be able to be changed, they can still choose whether they found the event interesting or not interesting to influence the algorithm.
- A way to identify or clarify whether someone is a Harvard student - that way the system knows whether to suggest Harvard-only events (same w/ other schools)
- Calendar integration
- Sub-types of multi-day events: multi-month long exhibits vs. couple-day/week-long festivals or showcases
- Search features should exist for "My List" as well
- Suggest events by location. First contingent on pulling data from more sources. Add a way to change university affiliation from settings.
- Friends - 



COMPLETED

- [x] Create an entirely different view for multi-day events. Multi-day events should no longer be treated as individual cards on the normal Discoveer page. On the normal event view, add a button that gives a drop-down list of the multi-day events on that day. This is a brief list (possibly scrollable, if the list is too long) that does not detract from the rest of the actual event cards.
- [x] Add a Search Bar to search for events by keyword. The results that come up should also have an option date view.
- [x] Create a button at the top to filter by tags. A user should be able to either select "recommended tags" (tags the user might be interested in), or type for a tag to add to the search (tag names come up as they type).
- [x] For all preview cards, regardless of whether it's on the "Discover" or "My List" screen, should have cleaner indicators for "Must Go" or "Maybe Going" - they shouldn't merely be tags; possibly mark them as icons.
- [x] All events should also have a button for "I'm Interested" - not necessarily commited to "Must Go" or "Maybe Going" but a way to express to the algorithm that they want to see more of these types of events in the future. The logic for this algorithm will added later.
- [x] Images aren't being framed correctly in cards. Render them as squares instead
- [x] There's currently an "add to Google Calendar" option, but there should also be an option to add to an Outlook or iOS calendar.
- [x] Headers like "Discover" or "My List" regenerate when sorting or opening a card. These shouldn't regenerate - keep them smooth throughout.
- [x] Ensure smooth animations throughout.
- [x] The Yardbird logo is not rendering for me.
- [x] The "Must Go" and "Might Go" icons that show are great, but also add indicator text as well ("Must Go" and "Might Go" to make it more intuitive).
- [x] Currently, there is a difference between main tags (Social, Career, Academic, etc.) and subtags (climate, arts, exhibition, etc.). Users should be able to filter by main tag, a feature that doesn't appear to be currently available. From now on, let's refer to main tags as "Type" rather "tags," to keep them distinct.
- [x] Regarding filtering: in addition to narrowing down to certain tags and types, users should be able to hide certain tags and types.
- [x] Add icons for the "Add to Calendar" buttons for Google, Outlook, and Apple.
- [x] Add a button to "jump to a day" so that users can select on a calendar which day they'd like to see events for.
- [x] The "Must Go" and "Might go" indicators shouldn't look like tags, but its own thing, and appear next to the "heart" button
- [x] The "Not for me" button should appear under the "I'm interested" button, with its own icon and very short explanation as well.
- [x] Add a button to jump back up to the top of the scren.
- [x] The "Jump to day" calendar should have a number for each day, representing the number of events on that day, taking into account filters, etc.
- [x] The header animation when switching to a different tab (discover, multi-day, my list) is a bit choppy. Make it smoother.
- [x] Missing events that actually exist: Some events by the Harvard Career Center are not showing up (e.g., "Pathways to Law School"; verify with https://careerservices.fas.harvard.edu). Understand the source of this discrepancy and make sure all other extractable sources aren't missing events either.
- [x] Keep the "Must Go" button to the right of the heart button. It shouldn't move to the left when clicked. Also, it should be reversable when clicked a second time.
- [x] The Multi-Day tab should be filterable, in a similar way that the normal Discover events are.
- [x] The "Not for me" button, when pressed, shouldn't immediately close and hide that event card. It should only hide that event card when a user switches to another view, so that a user can still change their mind and undo their button press if desired.
- [x] Create a tag for "free food"
- [x] I don't see the button to jump back up to the top the screen ("back to today") when scrolling down the events list.
- [x] The "Might Go" button should be unselectable from its event card view, the same way that "Must Go" is unselectable
- [x] Make a cool yet subtle "explosion/confetti" animation when "Must Go" is selected. Do the same for "Might Go," but subtler.
- [x] For some events, their descriptions aren't showing up (e.g., Two-Part B2C Hackathon: Concept Testing with AI). Make sure that for all sources, a description is captured.
- [x] Similarly, for som events, their locations aren't showing up (e.g., Leaders in Tech Series: AI in National Security, Widener Library Tour for HUID Holders, etc.). All location names should be clickable.
- [x] Change "Must Go" to "I'm Going!" and "Maybe Going" to "Maybe I'll Go" (the button reads "I'll Go!" until pressed, then "I'm Going!")
