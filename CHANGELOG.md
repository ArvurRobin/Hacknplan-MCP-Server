# Changelog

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
