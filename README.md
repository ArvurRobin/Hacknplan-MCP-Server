# Hack'n'Plan server for AI assistants

Lets your AI work with your Hack'n'Plan projects. It speaks the Model Context Protocol (MCP), an open standard, so you can use Claude, Mistral, Perplexity, Codex, Gemini CLI and others, even several at once. [Which AIs work](#which-ais-work) has the details, including why ChatGPT's website can't connect yet.

The server runs on your own Linux server and sleeps when nobody needs it. This is version 1.8.0 ([what changed](CHANGELOG.md)).

## Quick start (Ubuntu and Debian)

You need a Linux server with systemd, a subdomain that points to it (an A record like `mcp.your-domain.de`) and a Hack'n'Plan key ([which boxes to tick](#1-create-a-hacknplan-key)). For a first try, use a throwaway project in Hack'n'Plan.

**1. Install.** The first run ends with a note that `api_key` is empty. That's fine.

```
sudo apt update && sudo apt install git nginx certbot python3-certbot-nginx
git clone https://github.com/ArvurRobin/Hacknplan-MCP-Server.git
sudo bash Hacknplan-MCP-Server/install.sh
```

**2. Fill in** `api_key`, `projects` and `domain`, then run the installer again. It tests everything.

```
sudo nano /opt/hacknplan-mcp/config.ini
sudo bash /opt/hacknplan-mcp/install.sh
```

**3. Connect nginx and get a certificate.** Use your own address in the last line.

```
sudo python3 /opt/hacknplan-mcp/server.py webserver nginx | sudo tee /etc/nginx/conf.d/hacknplan-mcp.conf
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d mcp.your-domain.de
```

Don't skip certbot. Without a certificate, others could read your secret key on its way.

**4. Add it to your AI** as a custom connector (or "MCP server") with the address `https://mcp.your-domain.de/mcp`. [Where to find that in your AI](#5-add-it-to-your-ai). This shows the secret key it asks for:

```
sudo grep ^secret_key /opt/hacknplan-mcp/config.ini
```

Then ask your AI: *Show me my Hack'n'Plan projects.*

The same steps with explanations, Caddy and Apache are under [Setup in detail](#setup-in-detail). If something fails, see [If something doesn't work](#if-something-doesnt-work).

## Which AIs work

Your AI needs two things: it can use MCP servers over the internet ("remote" or "streamable HTTP"), and it can send a key (often called "API key", "bearer token" or "request header").

| AI | Does it work? |
| --- | --- |
| Claude (web, desktop, mobile) | Yes, tested. If your dialog can't send a key, your plan doesn't have that option yet. |
| Mistral (Le Chat / Vibe) | Should work. It accepts [bearer tokens](https://docs.mistral.ai/vibe/work/connectors/mcp-connectors). |
| Perplexity | Should work. It accepts [API keys](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors). |
| Codex from OpenAI | Should work. It accepts [bearer tokens](https://learn.chatgpt.com/docs/extend/mcp). |
| Gemini CLI | Should work. It accepts [request headers](https://geminicli.com/docs/tools/mcp-server). |
| Grok | Unknown. It has [custom connectors](https://docs.grok.com/grok/connectors), but its documentation doesn't say whether they can send a key. |
| ChatGPT's website | **Not yet.** It only offers [OAuth or no sign-in at all](https://developers.openai.com/api/docs/guides/developer-mode), and this server has no OAuth. |
| Others | Yes, if they can do the two things above. |

"Should work" means that the AI's documentation (December 2026) describes everything that is needed, but nobody has tried it with this server yet.

## What's inside

| File | What it is |
| --- | --- |
| `config.ini` | All settings. The only file you need to edit. |
| `install.sh` | Installs, updates, tests and removes the server. |
| `server.py` | Starts the program. |
| `hacknplan_mcp/` | The program. Python 3.8 or newer, no extra packages needed. See [Reading the code](#reading-the-code). |
| `CHANGELOG.md` | What changed in each version. |
| `LICENSE` | The MIT license. |
| `tests/` | Automatic tests. The server doesn't need them. |
| `pyproject.toml` | Settings for the tools that check the style of the code. The server doesn't need them. |

What your AI can do:

- **Tasks and user stories:** find, read, create, change, duplicate, convert, put in order
- **Inside of a task:** subtasks, comments, tags, members, dependencies in both directions, logged time, the picture on the card
- **Tags of a project:** create, rename, change the color
- **Boards and milestones:** create, change, close, reopen, duplicate with all tasks, choose the default board. When a board is closed, its open tasks can move to another one.
- **Calendar:** show the events between two days
- **Game design model:** read it as an overview or as one long text, create, change, duplicate and reorder elements, comment on them, see their progress
- **Attachments:** open images and documents
- **Members:** invite somebody by email (nobody can be removed)
- **Undo:** take back what was changed through this server

You decide for each of these what your AI may do. Changing the project itself, changing roles, creating projects, attaching files and deleting are switched off until you allow them. See [Permissions](#permissions).

## Permissions

`config.ini` has a line for everything your AI can work with. Each line has one of these levels, and every level includes the ones before it:

| Level | What your AI can do |
| --- | --- |
| `off` | No access. The AI doesn't see it. |
| `read` | Look at it |
| `write` | Also create and change it |
| `delete` | Also delete it |

The lines are in five groups. Not every level makes sense everywhere, so some lines accept fewer of them:

| Group | Line | Levels | After installing |
| --- | --- | --- | --- |
| `[permissions.tasks]` | `tasks` | off, read, write, delete | write |
| | `subtasks` | off, read, write, delete | delete |
| | `assigned_members` | off, read, write | write |
| | `comments` | off, read, write, delete | write |
| | `logged_time` | off, read, write, delete | write |
| | `attachments` | off, read, write | read |
| | `tags` (the list of tags) | off, read, write, delete | write |
| `[permissions.planning]` | `boards` | off, read, write, delete | write |
| | `milestones` | off, read, write, delete | write |
| `[permissions.design_model]` | `design_elements` | off, read, write, delete | write |
| | `comments` | off, read, write, delete | write |
| | `attachments` | off, read, write | read |
| `[permissions.project]` | `description` | off, read, write | read |
| | `stages`, `categories`, `importance_levels`, `design_element_types` | read, write | read |
| | `new_projects` | off, write | off |
| `[permissions.members]` | `members` (the list of members) | off, read | read |
| | `invitations` | off, write | write |
| | `roles` | off, read, write | read |
| | `member_roles` (who has which role) | off, read, write | read |

For example, this AI can read everything about tasks and comment on them, but it can't change them. It doesn't see who has logged how much time:

```
[permissions.tasks]
tasks = read
subtasks = read
assigned_members = read
comments = write
logged_time = off
attachments = read
tags = read
```

Good to know:

- **A part needs its whole.** With `tasks = off`, everything else in that group is off as well, except for the list of tags. The same goes for `design_elements`.
- **What counts is the thing that changes.** Moving a task to a board changes the task. That needs `tasks = write`, and `boards = read` to find the board.
- **Deleting a whole deletes its parts.** `tasks = delete` is enough to delete a task that has comments and logged time.
- **`off` hides, but it can't clean up texts.** If a description or a comment mentions something hidden, the AI can still read it there. With `members = off`, names still appear where somebody has written something or is assigned to a task.
- **Undo needs the same permission** as the change itself. Whether an undo may delete new tasks, boards and so on is a setting of its own: `remove_new_items` under `[undo]`.
- **A missing line** means `read`, or `off` where `read` isn't possible.

The permissions are the same for every AI and every project. `projects` under `[hacknplan]` decides which projects the AI sees at all.

After changing permissions, start a new chat so that your AI sees the new list of tools. This shows what applies right now:

```
sudo python3 /opt/hacknplan-mcp/server.py check
```

## Setup in detail

You need a Linux server with systemd and a domain. The commands are for Debian and Ubuntu.

For the first try, create a throwaway project in Hack'n'Plan and enter its name under `projects` in step 3. Then your AI can't touch anything else.

### 1. Create a Hack'n'Plan key

In Hack'n'Plan, click your picture, then **Settings > API > Create**. Name it `MCP server` and tick:

- Projects: **Read** and **Admin** (Admin is needed for boards, milestones, invitations, roles and the project itself)
- Work Items: **Read** and **Write**
- Design Model: **Read** and **Write**

The key is shown only once, so keep the page open until step 3.

### 2. Point a subdomain at your server

Create an **A record** such as `mcp.your-domain.de` with the IPv4 address of your server. Don't add an AAAA record, because the settings for nginx in step 4 only listen on IPv4.

### 3. Install

Download the files to your server and install them. The first run ends with a note that `api_key` is empty, which is fine:

```
sudo apt install git
git clone https://github.com/ArvurRobin/Hacknplan-MCP-Server.git
sudo bash Hacknplan-MCP-Server/install.sh
```

You can also copy the folder to the server with `scp -r` instead.

The installer copies everything to `/opt/hacknplan-mcp`. Only edit the `config.ini` there. The one in the downloaded folder is an empty template, so your keys never end up on GitHub.

Enter your Hack'n'Plan key (`api_key`) and your address (`domain`). In nano, Ctrl+O saves and Ctrl+X closes:

```
sudo nano /opt/hacknplan-mcp/config.ini
```

Run the installer again. It tests the key and the server:

```
sudo bash /opt/hacknplan-mcp/install.sh
```

On Debian and Ubuntu, the installer also adds two packages: `python3-pil` for large images and types like TGA or PSD, and `poppler-utils` for PDF files. If you don't want them, set both `attachments` lines in the `config.ini` of the downloaded folder to `off` before the first run. On other systems, install Pillow and pdftotext yourself.

### 4. Connect your web server

It handles HTTPS and passes requests on to the server. Pick the one you already use. If you have none, take nginx, because it needs the least memory.

**nginx**

```
sudo apt install nginx certbot python3-certbot-nginx
sudo python3 /opt/hacknplan-mcp/server.py webserver nginx | sudo tee /etc/nginx/conf.d/hacknplan-mcp.conf
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d mcp.your-domain.de
```

**Caddy** (gets the certificate by itself)

```
sudo python3 /opt/hacknplan-mcp/server.py webserver caddy | sudo tee -a /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

**Apache**

```
sudo apt install certbot python3-certbot-apache
sudo a2enmod proxy proxy_http
sudo python3 /opt/hacknplan-mcp/server.py webserver apache | sudo tee /etc/apache2/sites-available/hacknplan-mcp.conf
sudo a2ensite hacknplan-mcp && sudo systemctl reload apache2
sudo certbot --apache -d mcp.your-domain.de
```

If a firewall is active, open ports 80 and 443.

With nginx and Apache, certbot switches on the encryption. Without it, your secret key and your projects travel in plain text, so only connect an AI when the test below works with `https://`.

Test it from any computer. **401 is the right answer here**, because the secret key is missing:

```
curl -i https://mcp.your-domain.de/mcp
```

#### Optional: only let certain addresses in

By default, every address may knock, and the secret key decides who gets in. That is the only way that works with every AI. If you only use AIs whose addresses you know, enter those under `allowed_ips` in `config.ini` and repeat this step. The test above then answers 403.

- **Claude** (web, desktop, mobile): `160.79.104.0/21, 153.61.208.0/20`, [published by Anthropic](https://platform.claude.com/docs/en/api/ip-addresses)
- **Programs on your computer**, such as Codex or Gemini CLI: the address of your own internet connection, which often changes
- **Other AIs:** look for "IP addresses" or "egress" in their documentation. Not every company publishes them.

### 5. Add it to your AI

Show your secret key. It's the same for every AI:

```
sudo grep ^secret_key /opt/hacknplan-mcp/config.ini
```

Every AI needs the same two things, whatever its menus are called:

- **Address:** `https://mcp.your-domain.de/mcp`
- **Key:** your secret key as a bearer token. If you have to enter a header yourself, it's `Authorization` with the value `Bearer` + space + your key. A header `X-API-Key` with only the key works too.

Many AIs ask before they use a tool. You can let the reading tools run without asking and keep the writing tools on "ask".

**Claude**

1. Open <https://claude.ai/customize/connectors> and choose **Add > Add custom connector**.
2. Enter the address and continue.
3. For the sign-in, choose **API key**, paste the secret key and send it as **Authorization: Bearer**.
   If your dialog has no **API key**, choose **No sign-in** and add the header under **Request headers**.

**Mistral**

1. Open **Connectors**, choose **+ Add Connector** and then **Custom MCP Connector**.
2. Enter a name without spaces and the address, and choose **Connect**.
3. When it asks how to sign in, use the bearer token.

**Perplexity**

1. Open **Plugins**, choose **Add custom > Add MCP connector** and then **Remote**.
2. Enter a name and the address. Under **Advanced**, choose **API Key** and paste the secret key.

**Codex**

Add this to `~/.codex/config.toml`, and put the secret key into the environment variable `HACKNPLAN_MCP_KEY`:

```
[mcp_servers.hacknplan]
url = "https://mcp.your-domain.de/mcp"
bearer_token_env_var = "HACKNPLAN_MCP_KEY"
```

**Gemini CLI**

```
gemini mcp add --transport http --header "Authorization: Bearer YOUR-SECRET-KEY" hacknplan https://mcp.your-domain.de/mcp
```

Then ask your AI: *Show me my Hack'n'Plan projects.*

## Changing settings

Edit `config.ini`. Changes work right away, without a restart. Test them with:

```
sudo python3 /opt/hacknplan-mcp/server.py check
```

After changing `port`, run `install.sh` and step 4 again. After changing `domain` or `allowed_ips`, run step 4 again.

With Apache, first remove the encrypted copy of the old settings, which certbot has made. Otherwise it stays in use. Certbot then creates it again. If it asks, choose to reinstall the existing certificate:

```
sudo a2dissite hacknplan-mcp-le-ssl
sudo rm /etc/apache2/sites-available/hacknplan-mcp-le-ssl.conf
```

After changing [permissions](#permissions), start a new chat so that your AI sees the new list of tools.

## What keeps you safe

- **Some things aren't possible at all**, because there is no code for them: deleting a project, removing a member, giving or taking away admin rights, changing a role that has admin rights.
- **You decide line by line** what the AI sees, changes and deletes. See [Permissions](#permissions).
- **Nothing is deleted** unless you set a line to `delete`. After installing, only subtasks have that level, because they can be brought back completely. The other exceptions are small things that the AI has added itself, such as a comment or an attachment: taking that back removes them again. If you allow deleting tasks, the AI has to ask before it deletes one with attachments.
- **An update never gives your AI more power.** New abilities that reach far, such as changing roles, stay off until you allow them.
- **Uploads can't leak files.** The AI has to send the content itself. It can't name a file on your server or an internet address. Programs and web pages are refused.
- **Undo.** The server remembers its last 200 changes. Ask your AI to take one back. If somebody changed the same thing since, it's left alone. A new story or design element isn't removed while it contains something that was added later, and a new tag isn't removed while tasks use it. The same goes for new stages, categories, roles and so on. New tasks, boards and so on stay in place, because removing them would mean deleting. Use `remove_new_items = yes` to allow that for one day after they were created.
- **Typos do no harm.** All names are checked before the first change is made.
- **Two locks, and a third if you want:** the server wants your secret key, and it runs as its own user that can only write its undo log. You can also [only let certain addresses in](#optional-only-let-certain-addresses-in).
- **Strangers can't block the server or keep it awake.** The key is checked before the rest of a request is read, and every request has a time limit. Requests without the key don't delay its sleep. They are in the log, with their address.
- **One key for all.** Every AI that has the secret key can do the same, and the undo log doesn't show which AI has made a change.
- **Your key goes nowhere else.** The server only talks to Hack'n'Plan. Attachments are downloaded from the address that Hack'n'Plan gives for them. If that is another server, it doesn't get your key.
- **Harmful attachments can't stop the server.** Word, Excel, PowerPoint and OpenDocument files are read by a separate program that may use 150 MB of memory and 60 seconds. Files with impossible columns or a DOCTYPE, which such attacks rely on, are refused.

### What comes back after deleting a task

Undo creates the task again with a new number. Description, board, stage, tags, members, subtasks and dependencies are the same as before, and tasks that waited for the deleted one wait for the new one. Hack'n'Plan always files new comments and logged time under the owner of the API key and with today's date, so their text says who wrote them originally and when.

Attached files are lost. That's why the AI has to ask you before it deletes a task with files.

If you deleted several things that belong together, such as a task and then its board, take the changes back one by one, beginning with the latest. The task then finds its way to the new board.

## Updating and removing

To update, download the new version and run its `install.sh`. Your settings stay as they are.

```
git -C Hacknplan-MCP-Server pull
sudo bash Hacknplan-MCP-Server/install.sh
```

If the installer lists new settings, copy those lines from the `config.ini` in the downloaded folder to `/opt/hacknplan-mcp/config.ini`. Then start a new chat, so that your AI sees new tools.

**Coming from a version before 1.8.0?** Your old section `[permissions]` still works, and your AI can do the same as before. To use the new groups, print them. They already have the levels that match your old settings:

```
sudo python3 /opt/hacknplan-mcp/server.py permissions
```

Then open `config.ini`, replace the whole old section `[permissions]` with that text and set `remove_new_items` under `[undo]` to what the last line says. If both are there, the new lines win.

**Coming from a version before 1.5.0?** Nothing has to change for Claude. The section `[claude]` is now called `[access]`, but the old name still works. To connect other AIs, set `allowed_ips = all` in `config.ini` and run [step 4](#4-connect-your-web-server) again, because older versions only let Anthropic's addresses in. With Apache, see [Changing settings](#changing-settings) first.

To remove the server:

```
sudo bash /opt/hacknplan-mcp/install.sh --remove
```

## Reading the code

A request from the AI passes these files in `hacknplan_mcp/` from top to bottom. Every function has a short description of what it does.

These words appear everywhere in the code:

| Word | What it means |
| --- | --- |
| item | A task, board, milestone, design element, tag, stage, role and so on. It's a dictionary, just as Hack'n'Plan has sent it. |
| kind | What sort of item it is, for example `"board"`. `ITEM_KINDS` in `items.py` lists all of them. |
| fields | The values of an item, with the names that Hack'n'Plan uses, for example `{"stageId": 3}`. |
| change | Everything that one call of a tool has changed. It has a number and can be taken back as a whole. |
| step | One part of a change. The undo log knows how to take it back. The types are listed at the top of `undo.py`. |
| path | An address inside of the API, for example `/projects/1/boards`. |

| File | What it does |
| --- | --- |
| `http_server.py` | Receives the request and checks the secret key. |
| `protocol.py` | Understands the message (MCP) and builds the answer. |
| `application.py` | Reads `config.ini` again if it has changed, and runs the tool. |
| `tools/` | What the AI can do, one file per topic. `registry.py` has the list of tools and checks permissions, `inputs.py` has what several tools share. |
| `project.py` | Knows a project and finds names: boards, tags, members and so on. |
| `items.py` | Reads and changes tasks, boards, milestones, design elements, tags and so on. |
| `stories.py` | Makes sure that a task in a user story keeps its own board and design element. |
| `changes.py` | Groups the steps of one change and records how to take it back. |
| `undo_log.py`, `undo.py` | Store the recorded steps, and take them back. |
| `api_client.py` | Sends the requests to Hack'n'Plan. |

These help them:

| File | What it does |
| --- | --- |
| `cli.py`, `settings.py`, `webserver_config.py` | Commands, `config.ini`, settings for nginx, Apache and Caddy. |
| `permissions.py`, `permission_text.py` | Which permissions there are, and their explanations in `config.ini`. |
| `http_messages.py` | Reads and sends HTTP, for requests from the AI and to Hack'n'Plan. |
| `file_reader.py`, `office_text.py`, `image_scaler.py` | Turn attachments into text or images. |
| `rendering.py`, `text.py` | Put tasks, dates, amounts and so on into words. |
| `schema.py`, `matching.py`, `ordering.py` and others | Check inputs, find names, sort lists. |

A good place to start is `tools/tags.py`, a short and complete tool. `tools/named_entries.py` does the part that tags have in common with stages, categories and roles. It checks the whole request first, then changes something inside of `with ChangeSet(project)`, and the undo works by itself.

As an example, this happens when the AI renames a tag:

1. `http_server.py` checks the key, and `protocol.py` finds out that the AI wants to call `save_tags`.
2. `registry.py` checks the input, finds the project and calls the function `save_tags` in `tools/tags.py`.
3. `save_tags` looks up the tag by its name (`project.py`) and makes sure that the new name is free. Both happen in `tools/named_entries.py`.
4. `change.update(...)` compares old and new, sends what is different (`items.py`, `api_client.py`) and writes the old name to the undo log.
5. `change.report(...)` returns the answer, with the number that `undo_change` needs.

Permissions are written as `group.name`, for example `tasks.comments`. A tool names its areas in `@Tool`, so it's only offered if one of them is allowed. Tools with several areas also check the one that a request is about, with `require_read`, `require_write` or `require_delete` from `settings.py`. A new area belongs in `permissions.py`, `permission_text.py` and `config.ini`.

To add a tool, write a function with the `@Tool` decorator in a file in `tools/`. The AI reads the docstring of the function as its description. A new file also has to be listed in `tools/__init__.py`.

The code follows the usual Python style (PEP 8 and PEP 257) with type hints. Two tools check that, with the settings in `pyproject.toml`. The server itself doesn't need them:

```
pip install black ruff
black . && ruff check .
```

Run the tests after every change. They need nothing but Python, take about 15 seconds and never contact Hack'n'Plan:

```
python3 -m unittest
```

### Why it needs so little

The server should need as little memory and CPU time as possible. If you change the code, please keep these rules:

- **Sleep when nobody needs it.** Only requests with the secret key count as use (`serve` in `http_server.py`).
- **Load late.** Some modules are only imported where they are needed, or avoided completely. A comment says so each time. Encryption is the largest one, so it waits for the first request to Hack'n'Plan.
- **Read bit by bit, forget early.** Long lists of tasks, the undo log and Office files are read in small parts, and only what the answer needs is kept.
- **Let another program do the heavy work.** Images, PDF and Office files are converted outside of the server. When that program ends, its memory is free.
- **Ask Hack'n'Plan as rarely as possible.** Names are remembered for five minutes (`cache.py`). A request costs more time than everything the server does with the answer.
- **Measure before you optimize.** At rest, the server needs about 13 MB, and 9 MB of that is Python itself. Clever code would save hardly anything, so readable code wins.

## If something doesn't work

Start with the test and the log:

```
sudo python3 /opt/hacknplan-mcp/server.py check
sudo journalctl -u hacknplan-mcp -n 30
```

| What you see | What to do |
| --- | --- |
| The AI can't connect, 401 | The secret key in your AI is different from the one in `config.ini`, or it isn't sent at all. Remove the connector and add it again. |
| `Refused ... wrong key` in the log | Somebody has called the server with a wrong key. If it wasn't your AI, you don't have to do anything: the key is too long to guess. |
| "config.ini doesn't let the AI ..." | The message names the line and its group. Change it if you want to allow this, see [Permissions](#permissions). |
| The AI wants to sign in with OAuth | This server has no OAuth. Look for "API key", "bearer token" or "request header" instead. If there is none, this AI can't connect yet. |
| 403 in the web server's log | `allowed_ips` in `config.ini` doesn't contain the address of your AI, or its addresses have changed. Correct it or use `all`, then run step 4 again. |
| 502 or 504 | The server doesn't start. Run `install.sh` again, it tests everything. |
| "Hack'n'Plan refused this" | The Hack'n'Plan key is missing a box from step 1. Create a new one. |
| The AI can't see an image | Try a smaller number for `largest_image_kb` in `config.ini`. |
| `status=226/NAMESPACE` in the log | Your vServer doesn't support the sandbox: `sudo bash /opt/hacknplan-mcp/install.sh --no-sandbox` |

## License

This project is under the [MIT license](LICENSE). You may use, change and share it, also commercially, as long as you keep the copyright and license notice. There is no warranty.
