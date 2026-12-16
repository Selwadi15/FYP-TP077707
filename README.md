# Ali Hussein M. Ahmad-TP077707-APD3F2605CS(AI)-Source Code

A user photographs an animal on a phone. A server names the species and gives a calibrated confidence. If the result
is confirmed and the species is threatened (IUCN Vulnerable, Endangered or Critically Endangered), the sighting becomes
an alert for registered conservation contacts. Low confidence gives an "unconfirmed" result with a reason and no alert.
This is my final year project (TP077707) and supports UN SDG 15, Life on Land.

The model recognises 40 species from iNaturalist photos. It classifies one photo at a time. It is not real-time
detection and it does not run on the phone.

## Admin login (demo account)

After step 9, create the admin with `tools/seed_admin.py --email admin@gmail.com` and type this password when asked:

- Email: admin@gmail.com
- Password: selwadi123

Then sign in at /admin.

## What is in the repository

| Folder | Content |
|---|---|
| app/ | the Flask app: model loading, routes, pages, database code, and the Kenali front end in app/static/css and app/static/js |
| db/ | SQL for PostgreSQL with PostGIS, and the species CSV files (including `species_groups.csv`: Mammals, Birds or Reptiles for each species) |
| tools/ | export of a model bundle, species photos, and `seed_admin.py` (the admin account and demo contacts) |
| training/ | data download, splits, training and evaluation scripts |
| tests/ | the tests of the app |
| results/ | saved experiment results (small files) |
| data/ | photos and manifests. It is never committed. |

## Run guide: from a fresh clone to a running app (Windows)

Every command is PowerShell and is run from the project folder unless it says otherwise. The paths and versions are the ones I
used. The steps are in order; do not skip the check in step 7.

**What you need first**

- Windows 11 and Git.
- Python 3.13 with the `py` launcher.
- PostgreSQL 19 with the PostGIS 3.7 extension installed on the server (`CREATE EXTENSION postgis` fails without it). I used the
  Windows service `postgresql-x64-19` and the `postgres` user. `psql` is not on the PATH, so the steps use its full path.
- No GPU: the app runs on the CPU.

**1. Clone**

```powershell
git clone <URL of the repository> kenali
cd kenali
```

**2. Virtual environment and packages**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The first line of requirements.txt points pip at the PyTorch CUDA wheels, which I used for training. The app itself runs on the CPU.

**3. Create the database**

```powershell
$psql = "C:\Program Files\PostgreSQL\19\bin\psql.exe"
& $psql -U postgres -c "CREATE DATABASE wildlife;"
```

`psql` asks for the password of `postgres` each time. To type it once, set `$env:PGPASSWORD = "..."` in this window. Use any
other database name if you like, and use it in every URL below.

**4. Tables, species and species text**

```powershell
& $psql -U postgres -d wildlife -f db\schema.sql
& $psql -U postgres -d wildlife -c "\copy species (scientific_name, common_name, iucn_status) FROM 'db/seed_species.csv' CSV HEADER"
& $psql -U postgres -d wildlife -f db\load_species_info.sql
```

Run all three from the project folder, because the species files are read by a relative path. `db\schema.sql` already holds everything that the migrations `db\migrations\002` to `006` add, so on a new database
**do not run the migrations**. They are only for a database made from the first version of schema.sql (see Database below).
The schema file also turns on PostGIS. `load_species_info.sql` loads the description, habitat, diet and look-alike of all 40 species.

**5. The four database logins**

`db\roles.sql` makes `wildlife_app`, `wildlife_contact`, `wildlife_admin` and `wildlife_demo` and gives each only what it needs.
Choose four passwords (avoid the characters `%`, `"` and `^`, which break the batch file) and keep them for step 6.

```powershell
& $psql -U postgres -d wildlife -v app_password=CHOOSE -v contact_password=CHOOSE -v demo_password=CHOOSE -v admin_password=CHOOSE -f db\roles.sql
```

The logins belong to the whole PostgreSQL server, not to one database. If they exist already (from another copy of the project),
this resets their passwords.

**6. Settings file**

```powershell
Copy-Item .env.local.example .env.local
```

Open `.env.local` and replace every `CHANGE_ME`: the four passwords from step 5 in `DATABASE_URL`, `DATABASE_URL_CONTACT`,
`DATABASE_URL_SITE_ADMIN` and `DATABASE_URL_DEMO`, the password of `postgres` in `DATABASE_URL_ADMIN` (used only by the admin tool
in step 9), and `SECRET_KEY`, which you can make with:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

`.env.local` is ignored by git. Never commit it. The file `.env.local.example` holds only placeholders.

**7. Check the logins**

```powershell
& $psql -U postgres -d wildlife -f db\check_roles.sql
```

Every line that says "expect" must show the value it names, so "read species text" must show `t` and "read exact_geom" must show
`f`. The `SET ROLE` queries at the end (six in all) must fail with "permission denied". PowerShell shows those lines in red as a
`NativeCommandError`; that is the expected result, not a problem with the check. If one line is wrong, do not start the app: this check is
what keeps exact locations away from the public part of it.

**8. Model weights**

The trained weights file `app\model\r50_ft40_s42\weights.pt` (94,667,455 bytes, about 90 MiB) is included in the repository, next to `classes.json` and `calibration.json`, and it is also supplied in the submission upload. No separate download is needed. The app does not start without it, so check that the file is there and has the right size. See Model weights below for the hash to check it against and the other way to rebuild it.

**9. The admin account**

```powershell
.\.venv\Scripts\python.exe tools/seed_admin.py --email you@example.org --name "Your Name"
```

The tool reads `DATABASE_URL_ADMIN` from `.env.local` and asks for the password twice (at least 10 characters). It is needed to
approve conservation contacts at `/admin`. For three approved test contacts, add `--demo-contacts` in a second run.

**10. Start the app**

```powershell
.\.venv\Scripts\python.exe app/run.py
```

Open http://127.0.0.1:8000. `/api/health` should say `exact_location_protected: true`. The phone camera and location need HTTPS, so for
a phone test put a tunnel in front of the port (the demo launcher below can start one).

**11. Run the tests**

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

See Tests below. They do not touch a database. On a fresh clone, without the weights and the photos, the suite passes and
reports 2 skipped (see Tests).

## Model weights

The app loads one model bundle from `app/model/<version>/`. The default version is `r50_ft40_s42` (40 species). The
folder holds three files, all included in the repository:

- `classes.json` and `calibration.json`: small text files.
- `weights.pt` (94,667,455 bytes, about 90 MiB): committed on purpose, although `.gitignore` excludes `*.pt`. It is also supplied in the submission upload.
To provide it, either copy `weights.pt` from the machine where the bundle was made into `app\model\r50_ft40_s42\`, or
If the file is missing or damaged, copy `weights.pt` from the submission upload into `app\model\r50_ft40_s42\`, or
rebuild it from the training run, if `results\runs\r50_ft40_s42\best.pt` is on this machine:
```powershell
.\.venv\Scripts\python.exe tools/export_model_bundle.py --run r50_ft40_s42 --version r50_ft40_s42_new
```

The export tool never overwrites an existing bundle, so it needs a new folder name. Then set `MODEL_VERSION` to that name.

To check that a copied file is the right one, compare its SHA-256 with the `weights_sha256` value in `calibration.json`:

```powershell
Get-FileHash app\model\r50_ft40_s42\weights.pt -Algorithm SHA256
```

The app does not check this hash itself.

**If `weights.pt` is missing,** the app does not start. `python app/run.py` stops with the line
`Cannot start: model bundle incomplete: ...\weights.pt not found`, followed by a pointer to this section, and nothing is
served. `start_demo.bat` then times out after 90 seconds and tells you to read the app window. The tests that load the
real bundle (`tests.test_parity` and the default-bundle tests in `tests.test_app`) are skipped with a message that names the file. All other tests use a stand-in
model and still pass.

## Database

The app needs no database to start: without one it classifies photos but saves nothing and sends no alerts. The full
setup uses PostgreSQL with PostGIS. I used PostgreSQL 19 and PostGIS 3.7, with the Windows service
`postgresql-x64-19`. The commands below use the full path of `psql`, which is not on the PATH. Run them from the project
folder, as the `postgres` user.

```powershell
$psql = "C:\Program Files\PostgreSQL\19\bin\psql.exe"
& $psql -U postgres -c "CREATE DATABASE wildlife;"
```

**New database.** Follow steps 3 to 5 of the run guide above. `db/schema.sql` already contains everything that migrations 002 to 006 add, so do not run the migrations on a new database.

**Existing database made from the first version of schema.sql.** Skip the guide's step 4 and run the migrations in
order. Migration 004 also loads `db/species_info.csv`. Migration 005 adds the accounts, the audit log and the corrections,
copies the old contacts into `users` and renames the old table to `stakeholders_old` (nothing is dropped). Run it together
with this version of the app, because the old code reads the old table. Migration 006 adds the diet column and loads
the CSV again; run it before the app starts, and run `db\roles.sql` again.

```powershell
& $psql -U postgres -d wildlife -f db\migrations\002_contacts.sql
& $psql -U postgres -d wildlife -f db\migrations\003_duplicates.sql
& $psql -U postgres -d wildlife -f db\migrations\004_species_info.sql
& $psql -U postgres -d wildlife -f db\migrations\005_accounts.sql
& $psql -U postgres -d wildlife -f db\migrations\006_species_diet.sql
```

**Roles and the check.** For both cases. `roles.sql` makes four logins: `wildlife_app` (the public routes),
`wildlife_contact` (sign in, register, a user's own alerts), `wildlife_admin` (the admin pages) and `wildlife_demo` (the
presenter page, SELECT only). Choose four passwords. The script is safe to run again, and it needs all four variables:

```powershell
& $psql -U postgres -d wildlife -v app_password=CHOOSE -v contact_password=CHOOSE -v demo_password=CHOOSE -v admin_password=CHOOSE -f db\roles.sql
& $psql -U postgres -d wildlife -f db\check_roles.sql
```

Every line of `check_roles.sql` that says "expect" must show the value it names, and the `SET ROLE` queries at the
end must fail with "permission denied". This is what keeps exact locations away from the public part of the app.

The text about each species (description, habitat, diet, look-alike) is in `db/species_info.csv`. After you
edit it, load it again with `db\load_species_info.sql`.

## Settings

The app reads its settings from environment variables. It also reads two optional files in the project folder, `.env`
and `.env.local`. Both are git-ignored. A value in `.env.local` wins over `.env`, and a real environment variable wins
over both. `.env.local.example` lists every setting. These matter most:

| Variable | Meaning |
|---|---|
| DATABASE_URL | the public routes. Use the login `wildlife_app`. Not set: the app saves nothing. |
| DATABASE_URL_CONTACT | the contact routes. Use the login `wildlife_contact`. Not set: those routes answer 503. |
| DATABASE_URL_SITE_ADMIN | the admin pages. Use the login `wildlife_admin`. Not set: the admin routes answer 503. |
| SECRET_KEY | signs the login cookie. Make a long random one (see `.env.local.example`). Without it a new key is made at each start and everybody is signed out. |
| DATABASE_URL_DEMO | the presenter page only. Use the login `wildlife_demo`, which can only SELECT (no email, no password hash). Read only when DEMO_MODE is true. |
| DEMO_MODE | `true` switches on the presenter page `/demo/live`. Off by default. |
| DATABASE_URL_ADMIN | the database owner. Used only by `tools/seed_admin.py`. The web app never reads it, even if it is in `.env.local` or `.env`. |

A connection string looks like `postgresql://wildlife_app:PASSWORD@localhost:5432/wildlife`. Do not connect the app as
`postgres`: that user ignores the privileges that protect exact locations. `/api/health` reports
`exact_location_protected` so you can see whether the public connection can read them.

## Run the app

```powershell
.\.venv\Scripts\python.exe app/run.py
```

Open http://127.0.0.1:8000. The phone camera and location need HTTPS, so for a phone test put a tunnel in front of the
port (the demo launcher below can start a Cloudflare tunnel).

## Accounts, admin and corrections

**Accounts.** A person registers on the Sign in tab (the address `/contact` opens it) with a name, an organisation, a
kind (scientist, NGO or vet), an email and a password of at least 10 characters. The email is only a login name: nothing
is ever sent to it. The password is stored as a hash. A new contact is `pending` and sees no alerts until an admin
approves it. Five wrong passwords lock the account for 15 minutes. A session ends after 30 minutes without use, or after
8 hours. A request that changes something needs the CSRF token of the session. Only scans made while signed in are linked
to the account.

**The admin.** An admin cannot be made through the web app. I make it once, as the database owner, with
`DATABASE_URL_ADMIN` set in the environment, `.env.local` or `.env`:

```powershell
.\.venv\Scripts\python.exe tools/seed_admin.py --email you@example.org --name "Your Name"
.\.venv\Scripts\python.exe tools/seed_admin.py --email you@example.org --reset      # new password for that admin
.\.venv\Scripts\python.exe tools/seed_admin.py --demo-contacts                      # three approved test contacts
```

The tool asks for the password twice. `--demo-contacts` makes `demo.scientist@example.org`, `demo.ngo@example.org` and
`demo.vet@example.org` with one shared password that I type; they are approved at once and an existing email is left
alone. After signing in at `/admin` (or with the "Open admin pages" button on the Account screen) the admin can approve,
reject, deactivate or reactivate an account, reset a password (the person must change it at the next sign in), read scans,
alerts and the audit log, open the exact location of an alert (each time writes an audit row) and see the same grid map
as the public. An approved contact also gets alerts for the scans of the last `BACKFILL_HOURS` hours (default 24, 0 turns
it off) that are confirmed, threatened and not duplicates. Nothing is sent by email.

**Corrections.** Under a result there is a "This is wrong" button. The person picks the species they think is right and it is
stored with the scan. A scan can be corrected for 24 hours, at most 3 times, and only by the person who uploaded it (the
result carries a token made from the scan id and `SECRET_KEY`). Corrections are rate limited. They do not change the
result and they do not change the count of found species. They are for me to read when I look at where the model fails.

**Species you have found.** The History tab shows how many of the 40 species Kenali has confirmed for the person. When
signed in the number comes from the account, and counts only scans made while signed in. Otherwise it is kept in the
browser (localStorage, species names and counts only) and "Clear history" clears it.

**Map.** The Map tab shows a grid of squares (about 11 km) with a count of confirmed scans and a species filter. It reads
only the masked positions. A contact also sees the grid for its own alerts. Under the squares it draws the land and the sea from `app/static/map/outline.json` (coastlines from Natural Earth, public domain, kept as a local file, so the app loads nothing from the internet), the axes in degrees N and E, and a few fixed city names (the list `CITIES` in `app/static/js/map.js`). The view zooms to fit the squares with some room round them, never closer than about 1.5 degrees. Without the file the grid is drawn alone. The map says "Map data: Natural Earth" under it.

Map data: Natural Earth (naturalearthdata.com), public domain.

## The Kenali front end

The app screen is called Kenali. It is plain HTML, CSS and JavaScript modules with no build step, no framework and no
file from the internet. All wording is in `app/static/js/strings.js`, the colours and sizes are in
`app/static/css/theme.css`, and the layout is in `app/static/css/app.css`. It follows the light or dark setting of the
phone. The bottom bar has five tabs, in this order: Species, Map, Scan, History and Sign in (Alerts). The columns are equal,
so the icons are evenly spaced and Scan is exactly in the middle. About is not a tab: it opens from the round info button at the
right of the header, which has the label "About Kenali". The screens are, in this order:

- **Scan**: camera or gallery, the location switch (off by default, for one photo), the result and the unconfirmed screen.
  A short photo tip sits above the camera button. While a photo is analysed the screen shows "Identifying..." with a spinner.
  A confirmed result opens with the name and one plain line such as "Likely a gaur, medium confidence", then the status in words.
  An unconfirmed result opens with a short message, a tip and a "Retake photo" button. Photos waiting to be sent are counted
  at the top ("2 scans waiting to send") until they are sent. The offline waiting list in IndexedDB is unchanged, so photos
  queued by an older version are still sent. Scan is the larger round button in the middle of the bar.
- **Species**: the guide of all 40 species with search, the filters All, Threatened and Other, and the filters Mammals,
  Birds and Reptiles. It reads `GET /api/species/guide`. The group of each species is in `db/species_groups.csv` (a new
  species needs one row there; a test checks that every species has exactly one group). Species with a display photo
  show it on the card (240 px thumbnail, filling its tile) and in the detail sheet, with a credit line (all 40 species have one); a species without a photo would show the
  leaf tile. See "Species photos" below.
- **Map**: the grid map described above.
- **History**: the last 30 photos identified on this phone, each with a 96 px thumbnail and a larger copy (about 640 px on the
  long side, JPEG), both drawn through a canvas (no EXIF). Tapping an entry opens a sheet with the submitted photo, a switch
  "Your photo" or "Species photo" (confirmed entries only), the name, status words, confidence and date, and for an
  unconfirmed entry the reasons that were saved. An entry made before this change, or one the browser would not store in full
  (quota), has only the thumbnail and says so. It never stores a location and it stays on the device. "Clear history"
  removes everything, the larger copies too. At the top it shows how many species the person has found. A larger copy is about 15 to 65 KB, so 30 entries are about 1.5 MB.
- **About** (the header button): how Kenali works, what the confidence and the status words mean, the privacy promise, and the photo credits.
- **Sign in**, which is called **Alerts** while a conservation contact is signed in. Ordinary users never need it. It
  starts with two buttons, "Log in" and "Create account", each opening its own form with a Back link and a link to the other form, and shows the alerts of an approved contact. The address `/contact` serves the same
  app and opens this tab. The login is a cookie that the page cannot read; no token is kept in the browser. A small badge on the tab shows how many alerts are new, only when there is at least one.

### Updates and the service worker

`/sw.js` is made by the server from `app/templates/sw.js`. The cache name is `kenali-` plus a hash of every shell file, and
the list of files is built from the static folder, so nothing has to be edited by hand when a file is added or changed.
A new version waits until the person taps Reload on the banner "A new version of Kenali is ready." The public species
guide is kept in its own cache (`kenali-data-v1`), so the Species tab also opens without a connection after one visit.
The species photos are saved one by one, the first time each is shown, in a third cache (`kenali-photos-v1`); they are
not in the install list. Results and the contact routes are never cached.

### Species photos

`tools/fetch_species_images.py` chooses and fetches one display photo per species from the iNaturalist export data (no API).
The dry run (default) scores the local photos and makes no network call; `--check-list` uses a hand-made list
(`tools/species_photo_list.txt`) and checks every id against the export CSVs; `--download` fetches the `large` image (falling
back to `medium`) of the picks on `inaturalist-open-data.s3.amazonaws.com`, resizes it to at most 800 px plus a 240 px
thumbnail, removes EXIF and writes `app/static/species/<slug>.jpg` and `<slug>_thumb.jpg` and `db/species_photo_credits.csv`.
The observation pages answered 403 to a script, so they are not read: the credit is "iNaturalist user <id>" with a link to
the observation. **The licence shown is the observation licence from the iNaturalist export; photos are served from
iNaturalist's open data set.** The same notice is in `db/species_photo_notice.txt` and in the About screen. All 40 species have a photo. Only images on
`inaturalist-open-data.s3.amazonaws.com` are used; a pick on another host is not fetched, and a species without a photo shows the leaf tile. A copy
of a CC BY-SA photo must stay under CC BY-SA. The photos are display images only and are not training data.

### Seeing the new version

The older versions installed a service worker with a cache named `wildlife-shell-v1` or `kenali-shell-v2`. Their workers
fetched from the network first, so an online reload should already show the new version. The steps below are for when it
does not, or when the phone was offline.

- Laptop (Chrome or Edge): open the app, press F12, open Application, then Service workers, press Unregister, then
  Storage, then "Clear site data". Close the tab and open the address again.
- Phone (Chrome): close every tab of the app, open the address, wait a few seconds, then close the tab and open it again.
  If the old screen still shows, open Chrome settings, Site settings, find the address, and choose Clear and reset.
- Phone (installed to the home screen): remove the icon, clear the site data as above, and add it again so that it
  takes the new name, icon and colours.

From now on an update needs none of this: the banner appears and Reload does the rest.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

This runs 383 tests in 17 modules on the CPU and does not touch any database. The FR-xx and NFR-xx labels in code comments and test names are the requirement ids from the project report. The tests never read `.env` or
`.env.local`. The modules are test_app, test_parity, test_contacts, test_auth, test_admin, test_corrections, test_map, test_backfill,
test_duplicates, test_reasons, test_species_info, test_species_photos, test_demo_live, test_roles_sql, test_ui_files (the front end files, not a browser),
test_guide and test_sw. `test_parity` needs the weights, `results/runs/r50_ft40_s42/test_predictions.csv` and the photos in `data/raw`, and the
default-bundle tests in `test_app` need the weights. When a file is missing they are skipped, with a message that names the
missing file, and the rest pass. On a fresh clone without the weights and the photos the result is `OK (skipped=2)`
(380 tests run, because the skipped test_app class counts once). With all the files in place all 383 run and pass.

## Demo launcher

For a presentation I use two batch files in the project folder.

1. Copy `.env.local.example` to `.env.local` and fill in the four database URLs (public, contact, admin and demo) and a
   `SECRET_KEY`. Keep `DEMO_MODE=true`. Never commit this file.
2. Double-click `start_demo.bat`. It checks that the PostgreSQL service `postgresql-x64-19` is running (with
   `sc query`) and tries `net start postgresql-x64-19` if it is not. Starting a service needs administrator rights, so
   if that fails it tells you to run the file as administrator or to start the service in services.msc. Then it starts
   the app in a minimised window (it is on the taskbar if you need to read an error), waits until `/api/health` answers,
   and opens http://127.0.0.1:8000 in the browser. It refuses to start while one of the settings above is missing or
   still says CHANGE_ME. If `cloudflared` is installed it starts the tunnel by itself, with no window and no question. The
   tunnel output goes to `%TEMP%\kenali_demo\tunnel.log`, outside the repository. The script waits up to 30 seconds for the
   `https://...trycloudflare.com` address. It prints the address on a line of its own, with nothing else on that line
   and a short label on the line above, so a triple-click selects only the address. It also copies the address to the
   clipboard. If no address appears it says so and shows the log path. The address is printed again as the very last
   line of the window, so it is visible without scrolling. When the file is started by double-click (its cmd.exe was
   started by explorer.exe), it saves the id of its own window in `.demo\launcher.pid` and the window stays open until you
   close it. Started from a terminal (VS Code, PowerShell, cmd), it saves nothing and does not wait, so that terminal is
   never touched. Closing the window does not stop the app or the tunnel, because they run in their own windows;
   `stop_demo.bat` stops them.
3. `stop_demo.bat` closes the app and the tunnel that `start_demo.bat` started, using the process ids saved in `.demo`
   (git ignores that folder). It checks the name and command line of each process first, so it never closes anything
   else. It then closes the launcher window saved by a double-click start, but only if that id is a live cmd.exe whose
   command line mentions `start_demo.bat` and whose parent is explorer.exe. It never closes the window it runs in, and
   it ignores an old, wrong or reused id. Run from a terminal, it leaves that terminal open. It then deletes the saved
   ids and the tunnel log. It leaves PostgreSQL running.
4. `show_link.bat` prints the current tunnel address again, in the same plain way (a label line, then the address alone),
   and copies it to the clipboard again. It reads the saved tunnel log, and only if the saved tunnel process is still
   running. If there is no tunnel, or the log has no address yet, it says so in one plain line.

With DEMO_MODE on, http://127.0.0.1:8000/demo/live shows the newest scans, alerts, accounts, corrections and audit log rows
of the database, refreshing every 2 seconds. It shows exact locations, so it is for the presenter only. It reads through
the `wildlife_demo` login, which can only SELECT. From the accounts it gets no email and no password hash, and from the
audit log no detail text, so it shows user numbers and display names. The admin pages are at http://127.0.0.1:8000/admin.
For a demo with a few people to sign in as, run `tools/seed_admin.py --demo-contacts` (see above). It answers only a request from this laptop, with no
proxy or tunnel header and a Host of `127.0.0.1` or `localhost`. Through a tunnel it is a plain 404. Anyone who has the
tunnel address can use the rest of the app, so do not leave a tunnel running with real data.
