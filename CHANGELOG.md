# Changelog

## 1.8.0 (2026-12-24)

You can now decide much more precisely what your AI may do.

**Updating:** nothing has to change. Your old section `[permissions]` still works, and your AI gets no new rights. To use the new groups, see "Updating" in the README: `server.py permissions` prints them with your current choices.

### Added

- **Permissions in five groups:** tasks, planning, design model, project and members, with 22 lines instead of 10. For example, comments, logged time, subtasks, assigned members and tags have their own line now, and so do stages, categories and roles.
- **Four levels:** `off`, `read`, `write` and `delete`. So you choose for each thing whether it may be deleted, not for everything at once.
- **`remove_new_items` under `[undo]`** replaces `delete = undo`.
- **`server.py permissions`** prints the permissions as text for `config.ini`, and `server.py check` shows them in groups.
- **Clear refusals:** the AI is told which line in which group doesn't allow something.

### Changed

- **`off` hides more than before.** The names of hidden boards, milestones, design elements and tags no longer appear in tasks, in error messages or in the list of changes. If tasks are off, their number and progress are hidden as well.
- **Copies follow the permissions.** A duplicated task has no subtasks or members if the AI may not add them.
- **Taking something back** needs the permission for exactly that part, for example for comments.

## 1.7.4 (2026-12-24)

Please skip 1.7.3 and install this version. `config.ini` doesn't need any changes.

### Fixed

- **The server could hang** after a milestone and its board were deleted and brought back. Hack'n'Plan gives a new milestone the id of a deleted one, and version 1.7.3 went around in circles then.

## 1.7.3 (2026-12-24)

Deleting was tested with the real Hack'n'Plan. `config.ini` doesn't need any changes.

### Fixed

- **Bringing back several deleted things** that belong together, such as a task and its board or a design element and its parent. The second one wasn't found, because it had a new number.
- **The default board** changed whenever another board was deleted.
- **Tasks that wait for others** can't change their stage in Hack'n'Plan. A deleted one now returns to its stage, and a stage can be set together with `depends_on` or `no_longer_depends_on`.
- **Tasks that waited for a deleted task** wait for it again after an undo.
- **Deleting logged time** left its comment on the task.
- **Smaller things:** a comment that is deleted and brought back twice only names its author once, and the answer to an undo mentions attached files that are lost.

## 1.7.2 (2026-12-24)

Attaching files and changing the project settings were tested with the real Hack'n'Plan. `config.ini` doesn't need any changes.

### Fixed

- **Creating a stage** failed with error 500, because Hack'n'Plan needs an icon. A new stage now gets the icon of a stage with the same status.
- **Taking back an upload** wasn't possible if the project already had a file with the same name. Hack'n'Plan adds a number to the new name then, and the answer now shows it.
- **Renaming a design element type** failed with error 405.

## 1.7.1 (2026-12-24)

Version 1.7.0 was tested with the real Hack'n'Plan. That showed some mistakes. `config.ini` doesn't need any changes.

### Fixed

- **Searching by closing date** found nothing, because Hack'n'Plan leaves that date empty. Now the last change of a closed task counts instead.
- **The whole design model as one text** only had the descriptions of the elements at the top.
- **If a name is already taken,** the message no longer gives advice that only fits some of the tools.

## 1.7.0 (2026-12-24)

This version closes most of the gaps between the server and Hack'n'Plan itself.

**Updating:** run `install.sh` of the new version as usual, then start a new chat so that your AI sees the new tools. Your `config.ini` keeps working. What reaches far is switched off until you allow it. The installer lists the new settings.

### Added

- **Finish a sprint:** when a board is closed, its open tasks can move to another board or the backlog in the same step.
- **Duplicate a board** with its tasks, or **a design element** with everything inside of it, up to 100 tasks and 50 elements at once.
- **Better search:** by creation and closing date, creator, estimate, tasks that nobody is assigned to, and a design element including everything inside of it. Results can be in reverse order.
- **What a task blocks:** dependencies are shown in both directions.
- **Progress of a design element** including the elements inside of it.
- **The whole design model as one text**, with all descriptions, and design elements can be reordered.
- **Calendar:** the events between two days.
- **Card pictures:** choose an attached image for the card of a task.
- **General info of a board** can be changed. The description of the project is shown.

### Added, but switched off

These need a line under `[permissions]` in `config.ini`:

- **`attachments = write`:** attach text files, images, PDF files and sounds. The AI has to send the content itself, so nobody can make it pass on a file from your server. Programs and web pages are refused.
- **`project_settings = write`:** change the description of the project, its stages, categories, importance levels and types of design elements.
- **`roles = write`:** create and change roles, and give them to members. Admin rights can neither be given nor taken away.
- **`new_projects = write`:** create projects. The server can't delete them again.
- **`delete = yes`** now also allows deleting a single comment or time entry.

### Fixed

- **Projects that count in days** showed their estimates as points. They are shown in hours now, together with the hours that one day has.

### For developers

- `tools/named_entries.py` has what tags, stages, categories and roles have in common.
- Eleven new tools need about 0.4 MB more memory and no measurable time.
- The tests now cover copying, searching, the design model, project settings and roles.

## 1.6.0 (2026-12-24)

This version needs less memory and CPU time. The tools, their answers and the security are the same as before, there are no new dependencies, and `config.ini` doesn't need any changes.

**Updating:** run `install.sh` of the new version as usual. One of the improvements is a setting for systemd, which it writes.

The everyday work was already small, so it only gets a little faster. The large savings are in the special cases that needed a lot. Measured on Ubuntu 24.04 with Python 3.12 and an imitation of Hack'n'Plan:

| | 1.5.1 | 1.6.0 |
| --- | --- | --- |
| Memory after opening a text file of 20 MB | 42.8 MB | 23.7 MB |
| Memory after `list_changes` with a very full undo log (12 MB) | 39.5 MB | 24.5 MB |
| Extra memory to recognize a photo of 20 MB | 18 MB | 0.3 MB |
| CPU time for searching 2000 tasks | 59 ms | 53 ms |
| Requests for changing 7 tags at once, before the first change | 8 | 1 |
| Awake while a stranger knocks every few seconds, with `sleep_after_minutes = 1` | all the time | 1 minute |
| Memory while it waits | 12.7 MB | 12.7 MB |
| CPU time to wake up | 22.6 ms | 21.9 ms |

### Less memory

- **Strangers can't keep the server awake.** Only requests with the secret key count as use. Before, somebody who tried addresses all over the internet could keep it in the memory all day. This matters most with `allowed_ips = all`.
- **Memory is given back.** After a large attachment, the server kept the memory until it went to sleep. A setting in the systemd service changes that.
- **The undo log stays out of the memory.** The old and new texts of a change are only kept for the one change that is taken back.
- **Large attachments aren't copied** just to find out whether they are text.
- **Refused requests** are read in small blocks and forgotten, instead of collecting up to 2 MB.

### Less CPU time

- **Python looks for unused objects less often.** It did so several times for each page of tasks and never found anything.
- **Changing several tags** reads the list of tags once, not once more for every tag.
- **Waking up** loads one module less.

### For developers

- The README has a new section, "Why it needs so little", with the rules behind this.
- New tests in `test_low_usage.py`: sleeping, the undo log, and binary files.

## 1.5.1 (2026-12-24)

This version makes the server more robust after a security review. `config.ini` doesn't need any changes.

**Updating:** if your server uses Apache or Caddy and `allowed_ips = all`, install this version soon. With nginx, create the web server settings again if you want to see the addresses of refused requests in the log.

### Fixed

- **Strangers could block the server.** It read a whole request before it checked the secret key. Behind Apache or Caddy, a single slow request without a key was enough to keep everybody else waiting. Now the key comes first. nginx wasn't affected, because it collects a request before it passes it on.
- **Time limit:** the 20 seconds for a request now count for all of it. Before, they started again with every byte.
- **`timezone`** accepted the path of any file, for example `/etc/passwd`. That did no harm, but it hid mistakes.

### Added

- **Refused requests are in the log**, with the address and whether the key was wrong or missing. The key itself is never written down.
- **Reminders to get a certificate** in `install.sh`, `server.py webserver` and the README, because the secret key isn't encrypted without one.

## 1.5.0 (2026-12-24)

This version is open to all AIs, not only to Claude. MCP is an open standard, so most of the server already worked with others. But the address filter only let Anthropic in, and names and documentation were written for Claude.

**Updating:** nothing has to change for Claude, and your `config.ini` keeps working as it is. To connect other AIs, set `allowed_ips = all` in `config.ini` and create your web server settings again. `README.md` explains it under "Updating and removing".

### Added

- **`allowed_ips = all`** lets every address through to the server, where the secret key decides who gets in. This is the default for new installations, because many AIs don't publish their addresses. You can still limit the addresses, as before.
- **README:** which AIs work, and how to add the server to Claude, Mistral, Perplexity, Codex and Gemini CLI.

### Changed

- **`[claude]` in `config.ini` is now called `[access]`.** The old name still works.
- **Requests from websites:** instead of a list with Anthropic's websites, every website with https may send requests. The secret key is still needed each time.
- **Neutral words** in all messages, comments, settings and documents.

### Not possible yet

- **ChatGPT's website** can't connect. It only offers OAuth or no sign-in at all, and this server has no OAuth. OpenAI's Codex can send the key and doesn't have this problem.

### Fixed

- **README:** with Apache, new web server settings had no effect after the first installation, because certbot keeps an encrypted copy of the old ones. The steps now include removing it.

## 1.4.4 (2026-12-24)

### Changed

- **`install.sh` installs what attachments need:** `python3-pil` for large and unusual images, and `poppler-utils` for PDF files. Before, you had to do that yourself. It only happens on Debian and Ubuntu, only if they are missing, and not if `attachments` is `off` in `config.ini`. If it fails, the server is installed anyway.

## 1.4.3 (2026-12-24)

Attachments were tested with the real Hack'n'Plan for the first time. That showed one mistake.

### Fixed

- **Size of attachments:** `get_tasks` and `get_design_model` showed sizes that were 1024 times too small, for example "36 bytes" instead of "36 KB". Files that are too large (over 25 MB) are now refused before they are downloaded.

## 1.4.2 (2026-12-24)

This version fixes how tasks in user stories get their board and design element. `config.ini` doesn't need any changes.

Whenever a task joins a story, Hack'n'Plan gives it the board and the design element of the story, and ignores what else was asked for. When a story moves to another board, all of its tasks follow, even those that were somewhere else. The server didn't know this.

### Fixed

- **Creating a task in a story:** it now gets the board and the design element that you asked for. Without a wish, it still follows the story.
- **Copying a task or a story:** the copies are in the same place as the originals. The same is true for a deleted task that comes back.
- **Moving a task into a story:** the answer mentions the new board and design element, and taking it back restores the old ones. This only works for changes made with this version or newer.
- **Moving a story:** taking it back also restores tasks that had a board or design element of their own.

### Also changed

- If a task was deleted in the meantime, taking a change back mentions that and continues with the rest, instead of stopping.

### For developers

- Seven new tests for tasks in stories. The imitation of Hack'n'Plan behaves like the real one here, which was checked first.
- The new file `stories.py` explains the rules.

## 1.4.1 (2026-12-23)

This version makes the code easier to read and understand. The tools, their descriptions and their answers are the same as before. `config.ini` doesn't need any changes, and older changes can still be undone.

### Easier to follow

- **Long functions are split into named steps**, for example sending a request, reading an HTTP answer, logging time, and checking whether something may be deleted.
- **Fewer tricks.** Short but cryptic expressions were replaced by plain conditions or by small functions whose names say what they do.
- **Less repetition.** What several files did in their own way now exists once: building addresses, checking for duplicate names, writing amounts with their unit, summarizing what has changed.

### Better documentation

- **README:** "Reading the code" now explains the words that appear everywhere in the code, and follows one request from Claude through all files.
- **Comments:** constants say their unit and why they have this value. The central functions describe their arguments, some with examples.
- **`undo.py`** lists every type of step that can be taken back, and the file in which that happens.

### Python best practices

- **Type hints everywhere.** Every function says what it takes and what it returns. The type checker mypy finds no mistakes.
- **Style rules are part of the project.** `pyproject.toml` has the settings for Black and Ruff, which check formatting, names, descriptions, imports and the size of functions. The server itself still needs nothing but Python.

### Size and speed

- The same as 1.4.0 within the accuracy of the measurements. The type hints and descriptions take about 20 KB of memory.
- The number of lines of code is practically the same (4,499 instead of 4,500), although the type hints are new.
- Correcting a time entry with an invalid value is refused right away, without asking Hack'n'Plan first.

## 1.4.0 (2026-12-23)

This version is about speed. The tools and their answers are the same as before.

Almost all of the time that Claude waits for an answer is spent between this server and Hack'n'Plan. So that is where most of the gain comes from. Measured with an imitation of Hack'n'Plan that takes 80 ms per answer:

| | 1.3.0 | 1.4.0 |
| --- | --- | --- |
| Change a task | 0.29 s | 0.16 s |
| Read a task with everything | 0.71 s | 0.32 s |
| Project overview after waking up | 2.01 s | 1.63 s |
| Search tasks 12 seconds after the last call | 0.32 s | 0.16 s |
| Link a task to a design element, after another change | 0.50 s | 0.16 s |
| CPU time of the first call | 22 to 24 ms | 15 to 17 ms |
| Memory after the first call | 23.5 MB | 22.9 MB |

### Quicker answers

- **Less waiting.** Hack'n'Plan allows five requests per second. Before, there was a pause after each one. Now five go out directly, and only then the server waits. It never sends more than allowed.
- **The connection stays open for 50 seconds** instead of 10, so the next call doesn't have to open a new one. The server notices if Hack'n'Plan has hung up in the meantime.
- **Fewer requests.** Changing a task no longer makes the server forget the design model. `get_design_model` always reads it fresh.
- **One full CPU core** may be used for a moment, instead of half of one. It's the same work, only done sooner. Other programs still go first.

### Less CPU time and memory

- **Certificates:** only the one that is needed is read, not all 150 that Linux knows. Certificates are checked as strictly as before.
- **Start:** Python doesn't look for things to clean up while the program is still loading. That saves about 6 percent.
- **Sleeping earlier:** the default for `sleep_after_minutes` is 5 instead of 10. After that, the remembered names are outdated anyway, and a sleeping server needs no memory at all. Your `config.ini` keeps its value, so change it there if you want this.

### For developers

- New tests for the limit of five requests per second and for a connection that was closed in the meantime.

## 1.3.0 (2026-12-23)

This version makes the server smaller and faster. It has the same tools, answers and settings as before, `config.ini` doesn't need any changes, and older changes can still be undone.

Measured with Python 3.12, the version of Ubuntu 24.04:

| | 1.2.1 | 1.3.0 |
| --- | --- | --- |
| Memory while it waits | 22.6 MB | 12.7 MB |
| Memory after it has talked to Hack'n'Plan | 27.2 MB | 23.2 MB |
| CPU time to wake up | 41 to 52 ms | 24 to 26 ms |
| Memory for sorting 2000 tasks by last change | 7.6 MB | 1.2 MB |
| Lines of the program | 6341 | 6181 |

### Less memory and CPU time

- **Encryption is loaded when it's needed**, which is the first request to Hack'n'Plan. Waking up and listing the tools work without it.
- **HTTP is read by a small module of its own**, `http_messages.py`. Python's version also loads everything for emails. Requests from Claude and answers from Hack'n'Plan share this module now.
- **Searches only keep the tasks that are shown.** Before, sorting by last change or position kept up to 2000 complete tasks in memory.
- **The undo log is read line by line** to find the next number, instead of loading all changes.

### Less code

- Subtasks and cards share the code that sorts them and restores their order.
- The fields of tasks, boards, milestones, design elements and tags are in one table, and the filters of the task search in another.
- Tools are declared with `@Tool` directly, without a second list of the same settings.
- A change is made and recorded in two plain lines. The extra function for both is gone.
- `details.py` and `targets.py` are one file, `inputs.py`. `log.py` is part of `application.py`.
- The README explained the code twice. Now there is one section, "Reading the code".

### Changed

- If a connection breaks, the message says "the connection was cut off" instead of Python's own words.

### For developers

- New tests for `http_messages.py`: every kind of answer that HTTP allows, broken answers and size limits.

## 1.2.1 (2026-12-23)

This version only makes the code easier to read. Everything works as before, and `config.ini` doesn't need any changes.

- Long functions are split into smaller ones with names of their own: downloading files, reading Excel and PowerPoint files, the design model, showing progress, creating tasks and restoring deleted tasks.
- Shortcuts that needed a second look are written out, for example when checking numbers, tag names and the order of new subtasks.
- The README has a new section "Reading the code" with a map of all important files.

## 1.2.0 (2026-12-23)

### New

- **Tags.** Claude can create, rename and recolor the tags of a project, up to 25 at once. Undo works. A new tag that is already on a task isn't removed by undo, so that no task loses it unnoticed.
- **Deleting tags** is part of the tool for deleting, so it needs `delete = yes` in `config.ini`. The tag disappears from all tasks. Undo creates it again and puts it back on them.
- **The project overview** shows the id and the color of every tag.

### Fixed

- **Sorting tasks by last change** shows the task that was changed last at the top. Before, the newest task always came first, because Hack'n'Plan doesn't apply this order. The server sorts the tasks itself now.
- **Logged time** in projects with more than 200 tasks that have time: the tasks that changed last are read first, as intended.

`config.ini` doesn't need any changes: whoever may change tasks may change tags as well. Start a new chat after the update, so that Claude sees the new tool.

## 1.1.0 (2026-12-23)

This version fixes everything that the first complete test with the real Hack'n'Plan has shown.

### Fixed

- **Adding subtasks** to an existing task no longer ends with an error. The rest of the request is carried out, and undo works.
- **Undoing a deleted subtask** works. The subtask returns to its old place and is checked off again if it was before. Changes that couldn't be undone because of this can be undone now, as long as they are still in the undo log.
- **Reordering subtasks** works for new lists as well. Hack'n'Plan sorts them wrong at first, so the server checks the result and tries again.
- **Changing a design element without a description** no longer reports an error, and it can be undone. Hack'n'Plan answers with an error although it saves the change, so the server checks what was really saved.
- **Turning a task into a user story** is no longer refused.
- **Turning a user story into a task** applies the category you choose.
- **Progress of boards and milestones** counts all tasks and estimates. Before, tasks that were added after the start date were missing.

### Safer

- **Undo keeps what was added later.** Hack'n'Plan deletes a design element or a user story together with everything inside. If something was added after it was created, undo now stops and names it.

### For developers

- New tests for changing and undoing tasks, subtasks and design elements. They use an imitation of Hack'n'Plan with the peculiarities of the real one.

Settings and tools are the same as before. `config.ini` doesn't need any changes.

## 1.0.0 (2026-12-23)

First release.
