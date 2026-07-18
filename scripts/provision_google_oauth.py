#!/usr/bin/env python3
"""One-time local script: runs the Google OAuth "installed app" consent flow
and prints a refresh token for the stargazing agent's Calendar Lambda.

Prerequisites (done once, manually, in Google Cloud Console):
  1. Create/select a project, enable the "Google Calendar API".
  2. Create an OAuth 2.0 Client ID of type "Desktop app".
  3. Note its Client ID and Client Secret.

Usage:
  python3 scripts/provision_google_oauth.py --client-id ... --client-secret ...

This opens a browser for you to grant read-only calendar access, catches the
redirect on a local port, exchanges the auth code for tokens, and prints the
JSON blob to store in Secrets Manager:

  aws secretsmanager put-secret-value \\
      --secret-id stargazer/google-oauth \\
      --secret-string '<the printed JSON>'

The refresh token is printed to your terminal, not written to disk -- treat
it as a credential and paste it directly into the `put-secret-value` command.
"""

import argparse
import http.server
import json
import secrets
import urllib.parse
import urllib.request
import webbrowser

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
REDIRECT_PORT = 8765
# 127.0.0.1, not "localhost": browsers sometimes resolve "localhost" to the
# IPv6 loopback (::1) while Python's HTTPServer only binds IPv4 by default,
# so the redirect lands on an address nothing is listening on.
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}"


def _capture_auth_code(expected_state: str) -> str:
    captured = {}

    class RedirectHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (stdlib method name)
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if params.get("state", [None])[0] != expected_state:
                self.wfile.write(b"<h1>State mismatch -- aborting.</h1>")
                return
            if "code" in params:
                captured["code"] = params["code"][0]
                self.wfile.write(b"<h1>Authorized. You can close this tab.</h1>")
            else:
                captured["error"] = params.get("error", ["unknown_error"])[0]
                self.wfile.write(b"<h1>Authorization failed. Check your terminal.</h1>")

        def log_message(self, *args):
            pass  # silence default request logging

    server = http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), RedirectHandler)
    while "code" not in captured and "error" not in captured:
        server.handle_request()

    if "error" in captured:
        raise SystemExit(f"Google OAuth authorization failed: {captured['error']}")
    return captured["code"]


def _exchange_code_for_tokens(client_id: str, client_secret: str, code: str) -> dict:
    data = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT_URI,
        }
    ).encode()
    request = urllib.request.Request(TOKEN_ENDPOINT, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=10) as resp:
        return json.loads(resp.read())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client-id", required=True, help="OAuth Desktop app Client ID from Google Cloud Console")
    parser.add_argument("--client-secret", required=True, help="OAuth Desktop app Client Secret")
    args = parser.parse_args()

    state = secrets.token_urlsafe(16)
    auth_query = urllib.parse.urlencode(
        {
            "client_id": args.client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    auth_url = f"{AUTH_ENDPOINT}?{auth_query}"

    print("Opening your browser to authorize calendar access...")
    print(f"If it doesn't open automatically, visit:\n  {auth_url}\n")
    webbrowser.open(auth_url)

    code = _capture_auth_code(state)
    tokens = _exchange_code_for_tokens(args.client_id, args.client_secret, code)

    if "refresh_token" not in tokens:
        raise SystemExit(
            "No refresh_token in the response -- Google only issues one on the first consent "
            "for a given client. Revoke this app's access at https://myaccount.google.com/permissions "
            "and re-run this script."
        )

    secret_json = json.dumps(
        {
            "client_id": args.client_id,
            "client_secret": args.client_secret,
            "refresh_token": tokens["refresh_token"],
        }
    )
    print("\nSuccess. Store this in Secrets Manager:\n")
    print(f"aws secretsmanager put-secret-value \\\n    --secret-id stargazer/google-oauth \\\n    --secret-string '{secret_json}'")


if __name__ == "__main__":
    main()
