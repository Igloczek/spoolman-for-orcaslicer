# An edit belongs to the filaments its preset was made for

**Decision (#47, #48, #52, #54):** an edit in OrcaSlicer goes to the filaments its preset was made for and whoever shares an `Orca: Profile` with them in Spoolman at that moment. Not to a preset name, a spool number or a server address: each of those can pass to something else. A shared profile's preset stays that profile's: its edits go to whoever is in it, as long as one filament it was made for is. If those filaments are gone, or all left for different profiles, nothing is sent and the plugin names the settings.

**State:** each entry has `meant_for`, by the `filament_id` a preset file can carry: `{"SPOOLMAN_S4": {"1": "<registered>"}}`. Per spool that is the spool's filament, per filament every member of the shared profile. An id the preset had before stays in it while it has a filament in common with the current one: OrcaSlicer writes the old id until it restarts, and after a new lead filament or a second spool of the same filament that edit is right. State without the key (0.2.4 and older) gets it from `shares_with`, without times. Until the first sync has added the times, an edit of a preset that goes is named, not sent, whether its spool is gone or presets change between spools and filaments: on another server that filament number can be another filament, and 0.2.4 dropped such an edit without a message.

**Same filament** means the same id and the same `registered` time from Spoolman; without a time the id decides. A client can't set that time, it survives upgrades (checked from 0.23.1 through 0.25.0 and 0.26.0 to 0.27.1), and a filament id used again gets a new one (checked on 0.23.1). It is stored in the database, so it should survive a move to another machine too; that wasn't tried. So the plugin never has to recognise a server: `/api/v1/info` has no identity, and addresses change. Neither the address nor its login is stored.

- **A file with another filament's id** is not used: its edits are named, nothing of it enters the state, and the next sync writes the file again. Its edits are not sent to its own filament either: the state has no baseline for them, so an edit can't be told from old memory.
- **A spool or filament number that means something else now** (another server, a number used again, a spool moved to another filament): the old preset goes and a new one is made under its own name, because OrcaSlicer 2.5 keeps the old one loaded. Filament slots don't follow, also in OrcaSlicer 2.6: on another server the same number is another physical spool. For a spool moved to another filament it is the same one, and picking the slot again is the accepted cost.
- **A save with an edit asks Spoolman for the spools first** (one request more, none for a save without an edit). If that fails, nothing is recorded and the next sync sends the edit.
- **A setting without a Spoolman field** stays in the preset when another spool of the same filament takes its name, unless the system profile sets it too. For another filament it goes.
- **A sync also sends the edits of presets that are about to go,** before those that stay, so a shared edit that failed halfway is finished after its spool is archived. Where both were edited, the preset that stays wins. An unsent edit of a filament that has joined a shared profile since goes to everyone in it, as one saved just after joining does.

**Known gaps, accepted:**

- A spool number means another filament but gets the same preset name (another server, or a spool moved to a filament with the same visible name): an edit made before OrcaSlicer restarts reaches the new filament. Way out: restart OrcaSlicer after such a change.
- After a sync has replaced the presets of another server, an edit of an old one that is still loaded is neither sent nor named. The changelog and README say to restart first.
- An edit of a filament whose last spool is archived is named, not sent. 0.2.4 sent it on a save. Way out: enter it in Spoolman.
- With one preset per spool, a shared edit was sent only halfway, and then the edited filament's last active spool is archived (#52): the profile's filaments it hadn't reached never get it. "Not saved to Spoolman" names the edited preset once, not those filaments. Way out: enter the value in Spoolman for them. Reproduced only with the tests' fake Spoolman.
- A setting without a Spoolman field, edited in a preset loaded before its shared profile got another first filament, is dropped: the file can't tell it from the earlier filament's own values, such as the colour. Way out: restart, then change it again.
- A plugin preset saved over another one with "Save As" keeps the first one's id, so the edit is named and undone. Way out: set the values in the spool's own preset.
- A name that passed on in several syncs without a restart: an edit for the same filament can be refused. Way out: restart, then change it again.
- After a name passed on, a second window that saves only old values can cause a "not saved" message although nothing was edited. Restarting that window ends it.
- 0.2.4 drops `meant_for` when it syncs, and has these bugs itself.

**Rejected:** recognising the server by its address (a new IP would drop edits, a reused one would misdirect them), and checking only in `push_saved` (the next sync would still send the edit).
