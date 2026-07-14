# Exporting X session cookies

xnostr reads your timelines using your own X login sessions — no paid API
needed. You do this once per account (and again if a session expires, which
typically takes months; xnostr alerts you via ntfy when that happens).

> **Why cookies?** X's official read API starts at $200/month. Using your own
> logged-in session is free and only reads your own public posts. Note this is
> not an official API — sessions can expire and need a quick refresh.

## Step-by-step (2 minutes per account)

1. Install a "cookies.txt" export extension in your browser:
   - Chrome/Brave/Edge: **Get cookies.txt LOCALLY**
   - Firefox: **cookies.txt**
2. Log in to [x.com](https://x.com) with the account you want to mirror.
3. While on x.com, click the extension icon → **Export** (Netscape format).
4. Save/rename the file to the X username, e.g. `myaccount.txt`, and put it in
   the `cookies/` directory on your server:

   ```
   /opt/xnostr/cookies/myaccount.txt
   ```

   (e.g. `scp myaccount.txt root@yourserver:/opt/xnostr/cookies/`)

5. Import the session:

   ```bash
   sudo -u xnostr /opt/xnostr/venv/bin/python /opt/xnostr/import_cookies.py
   ```

You should see `✓ myaccount: session imported`.

## Tips

- **One session can read all accounts.** Timelines of public accounts are
  readable by any logged-in session, so even if only one account's cookies are
  valid, the bridge keeps working for all of them. Importing all of them gives
  you redundancy and higher rate limits.
- **Keep the files private.** Anyone with these cookies can act as your X
  account. The installer sets `cookies/` to mode 700; leave it that way.
- **Refreshing:** if the dashboard shows `X sessions active: 0/…` (you'll also
  get an ntfy alert), just repeat the export and run the import script again.
- Log out of the browser session? That invalidates the cookie — export, then
  simply close the tab instead of logging out.
