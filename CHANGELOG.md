# Changelog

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
