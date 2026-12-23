# Hack'n'Plan server for Claude

Lets Claude work with your Hack'n'Plan projects. It runs on your own Linux server and sleeps when nobody needs it. This is version 1.2.1 ([what changed](CHANGELOG.md)).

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

**4. Add it to Claude** at <https://claude.ai/customize/connectors> as a custom connector with the address `https://mcp.your-domain.de/mcp`. This shows the secret key it asks for:

```
sudo grep ^secret_key /opt/hacknplan-mcp/config.ini
```

Then ask Claude: *Show me my Hack'n'Plan projects.*

The same steps with explanations, Caddy and Apache are under [Setup in detail](#setup-in-detail). If something fails, see [If something doesn't work](#if-something-doesnt-work).

## What's inside

| File | What it is |
| --- | --- |
| `config.ini` | All settings. The only file you need to edit. |
| `install.sh` | Installs, updates, tests and removes the server. |
| `server.py` | Starts the program. |
| `hacknplan_mcp/` | The program. Python 3.8 or newer, no extra packages needed. See [Reading the code](#reading-the-code). |
| `CHANGELOG.md` | What changed in each version. |
| `tests/` | Automatic tests. The server doesn't need them. |

What Claude can do:

- **Tasks and user stories:** find, read, create, change, duplicate, convert, put in order
- **Inside of a task:** subtasks, comments, tags, members, dependencies, logged time
- **Tags of a project:** create, rename, change the color
- **Boards and milestones:** create, change, close, reopen, choose the default board
- **Game design model:** read, create and change elements, comment on them
- **Attachments:** open images and documents (read-only)
- **Members:** invite somebody by email (nobody can be removed)
- **Undo:** take back what was changed through this server

## Setup in detail

You need a Linux server with systemd and a domain. The commands are for Debian and Ubuntu.

For the first try, create a throwaway project in Hack'n'Plan and enter its name under `projects` in step 3. Then Claude can't touch anything else.

### 1. Create a Hack'n'Plan key

In Hack'n'Plan, click your picture, then **Settings > API > Create**. Name it `Claude` and tick:

- Projects: **Read** and **Admin** (Admin is needed for boards, milestones and invitations)
- Work Items: **Read** and **Write**
- Design Model: **Read** and **Write**

The key is shown only once, so keep the page open until step 3.

### 2. Point a subdomain at your server

Create an **A record** such as `mcp.your-domain.de` with the IPv4 address of your server. Don't add an AAAA record, because Claude connects over IPv4.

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

Two packages are optional. The first lets Claude open large images and types like TGA or PSD, the second PDF files:

```
sudo apt install python3-pil poppler-utils
```

### 4. Connect your web server

It handles HTTPS and lets only Anthropic's addresses through. Pick the one you already use. If you have none, take nginx, because it needs the least memory.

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

Test it from any computer. **403 is the right answer here**, because only Anthropic's addresses may come in:

```
curl -i https://mcp.your-domain.de/mcp
```

### 5. Add it to Claude

Show your secret key:

```
sudo grep ^secret_key /opt/hacknplan-mcp/config.ini
```

1. Open <https://claude.ai/customize/connectors> and choose **Add > Add custom connector**.
2. Enter the address `https://mcp.your-domain.de/mcp` and continue.
3. For the sign-in, choose **API key**, paste the secret key and send it as **Authorization: Bearer**.
   If your dialog has no **API key**, choose **No sign-in**. Under **Request headers**, add `Authorization` with the value `Bearer` + space + your key.
4. Add it. On the connector's page, you can let the reading tools run without asking and keep the writing tools on "ask".

Then ask Claude: *Show me my Hack'n'Plan projects.*

## Changing settings

Edit `config.ini`. Changes work right away, without a restart. Test them with:

```
sudo python3 /opt/hacknplan-mcp/server.py check
```

After changing `port`, run `install.sh` and step 4 again. After changing `domain` or `allowed_ips`, run step 4 again.

If you allow or forbid whole areas under `[permissions]`, start a new chat so that Claude sees the new list of tools.

## What keeps you safe

- **Some things aren't possible at all**, because there is no code for them: deleting a project, removing a member, giving somebody admin rights, uploading or deleting attachments.
- **No task, board, milestone, design element or tag is deleted** unless you change `delete` in `config.ini`.
- **Undo.** The server remembers its last 200 changes. Ask Claude to take one back. If somebody changed the same thing since, it's left alone. A new story or design element isn't removed while it contains something that was added later, and a new tag isn't removed while tasks use it. With `delete = no`, new tasks, boards and so on stay in place, because removing them would mean deleting. Use `delete = undo` to allow that.
- **Typos do no harm.** All names are checked before the first change is made.
- **Three locks:** the web server lets only Anthropic's addresses in, the server wants your secret key, and it runs as its own user that can only write its undo log.
- **Your key goes nowhere else.** The server only talks to Hack'n'Plan. Attachments are downloaded from the address that Hack'n'Plan gives for them. If that is another server, it doesn't get your key.
- **Harmful attachments can't stop the server.** Word, Excel, PowerPoint and OpenDocument files are read by a separate program that may use 150 MB of memory and 60 seconds. Files with impossible columns or a DOCTYPE, which such attacks rely on, are refused.

### What comes back after deleting a task

Undo creates the task again with a new number. Description, board, stage, tags, members, subtasks and dependencies are the same as before. Hack'n'Plan always files new comments and logged time under the owner of the API key and with today's date, so their text says who wrote them originally and when.

Two things are lost: attached files, which is why Claude has to ask you before it deletes a task with files, and the links of other tasks that depended on the deleted one.

## Updating and removing

To update, download the new version and run its `install.sh`. Your settings stay as they are.

```
git -C Hacknplan-MCP-Server pull
sudo bash Hacknplan-MCP-Server/install.sh
```

If the installer lists new settings, copy those lines from the `config.ini` in the downloaded folder to `/opt/hacknplan-mcp/config.ini`. Then start a new chat, so that Claude sees new tools.

To remove the server:

```
sudo bash /opt/hacknplan-mcp/install.sh --remove
```

## Reading the code

A request from Claude passes these files in `hacknplan_mcp/` from top to bottom:

| File | What it does |
| --- | --- |
| `http_server.py` | Receives the request and checks the secret key. |
| `protocol.py` | Understands the message (MCP) and builds the answer. |
| `application.py` | Reads `config.ini` again if it has changed, and runs the tool. |
| `tools/` | What Claude can do, one file per topic. `registry.py` has the list of tools and checks permissions. |
| `project.py` | Knows a project and finds names: boards, tags, members and so on. |
| `items.py` | Reads and changes tasks, boards, milestones, design elements and tags. |
| `changes.py` | Groups the steps of one change and records how to take it back. |
| `undo_log.py`, `undo.py` | Store the recorded steps, and take them back. |
| `api_client.py` | Sends the requests to Hack'n'Plan. |

A good place to start is `tools/tags.py`, a short and complete tool. It checks the whole request first, then changes something inside of `project.start_change()`, and the undo works by itself.

To add a tool, write a function with the `@tool` decorator in a file in `tools/`, and add the file to `tools/__init__.py`. Claude reads the docstring of the function as its description.

Run the tests with `python3 -m unittest`. They don't need a Hack'n'Plan account.

## If something doesn't work

Start with the test and the log:

```
sudo python3 /opt/hacknplan-mcp/server.py check
sudo journalctl -u hacknplan-mcp -n 30
```

| What you see | What to do |
| --- | --- |
| Claude can't connect, 401 | The secret key in Claude is different from the one in `config.ini`. Remove the connector and add it again. |
| 403 in the web server's log | Anthropic's addresses have changed. Compare `allowed_ips` with <https://platform.claude.com/docs/en/api/ip-addresses>, then run step 4 again. |
| 502 or 504 | The server doesn't start. Run `install.sh` again, it tests everything. |
| "Hack'n'Plan refused this" | The Hack'n'Plan key is missing a box from step 1. Create a new one. |
| Claude can't see an image | Try a smaller number for `largest_image_kb` in `config.ini`. |
| `status=226/NAMESPACE` in the log | Your vServer doesn't support the sandbox: `sudo bash /opt/hacknplan-mcp/install.sh --no-sandbox` |

## How the code is organized

Start reading in `cli.py`. Every function has a short description of what it does.

| Module in `hacknplan_mcp/` | What it does |
| --- | --- |
| `cli.py`, `settings.py`, `webserver_config.py` | Commands, `config.ini`, settings for nginx, Apache and Caddy |
| `http_server.py`, `protocol.py`, `application.py` | The way of a message from Claude: web request, MCP message, tool |
| `tools/` | One module for each topic. A function with `@tool` is something Claude can do. `registry.py` keeps the list |
| `context.py`, `project.py`, `items.py` | Projects, finding things by name, reading and changing them |
| `changes.py`, `undo_log.py`, `undo.py` | Recording changes and taking them back |
| `api_client.py` | The connection to Hack'n'Plan |
| `file_reader.py`, `office_text.py`, `image_scaler.py` | Turning attachments into text or images |
| `schema.py`, `matching.py`, `ordering.py`, `text.py` and others | Small helpers |

To add a tool, write a function with `@tool` in one of the modules in `tools/`. A new module also has to be listed in `tools/__init__.py`.

Run the tests after every change. They need nothing but Python, take about 15 seconds and never contact Hack'n'Plan:

```
python3 -m unittest
```
