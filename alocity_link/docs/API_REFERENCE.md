# Alocity Link — the Alocity API as used

Seven endpoints, plus one supporting lookup. Alocity performs all downstream processing —
user creation, group membership, face enrollment, credential issuance and message delivery.
This application's only responsibility is to call the right endpoint at the right moment
with the right payload.

Base URL: `https://api.alocity.com/v1/integration-management`
Reference documentation: [apidocs.alocity.com](https://apidocs.alocity.com)

Everything below was established against the live API during the proof of concept. Where
observed behaviour differs from the published documentation, the observed behaviour is what
the client implements, and it is called out.

---

## The endpoints

| # | Call | Method and path | Purpose |
| --- | --- | --- | --- |
| 1 | Authenticate | `POST /accesstoken` | Exchange the long-lived access key for a short-lived bearer token. The first call on every start. |
| 2 | Get users | `GET /user/page` | Read every existing Alocity user, page by page, to reconcile against. |
| 3 | Create user | `POST /user` | Create the record for a net-new resident. |
| 4 | Associate with group | `POST /group/{groupId}/users` | Place a user into the access group that defines which doors they may use. |
| 5 | Create selfie invitation | `POST /selfie-invitation` | Ask Alocity to send the face-enrollment invitation, by email and/or text. |
| 6 | Create mobile credential | `POST /mobile-credential/{userId}` | Issue the credential that turns the resident's phone into their key. |
| 7 | Delete user | `DELETE /user/{userId}` | Remove a resident. Only ever called with both safety gates open. |
| — | Get groups | `GET /groups` | Supporting lookup, used only when the group is configured by name. Cached. |

---

## The response envelope

Every response, including successful ones, wraps its result:

```json
{
  "hasErrors": false,
  "applicationEvents": [],
  "payload": { }
}
```

**HTTP 200 is not the same as success.** A 200 carrying `hasErrors: true` is a business
failure — a duplicate email, an invalid group, a rejected phone format — and the client
treats it exactly like a 4xx or 5xx. Alocity's own event codes are preserved and logged,
because they are far more specific than anything this application could invent.

A small number of failures do not use the envelope at all: a plain-text `Unauthorized
access` body has been observed on a 401. Those are handled too, with the raw response text
carried in the error so nothing fails silently.

---

## Authentication and the session

- `POST /accesstoken` takes `{"accessKey": "…"}` and returns a JWT as its payload, valid for
  about an hour. The expiry is read from the token's own `exp` claim rather than assumed;
  a token that is not a readable JWT is treated as lasting an hour.
- Every other call carries it as `Authorization: Bearer <jwt>`.
- **Generating a new token immediately invalidates the previous one**, so one token is
  fetched per run and reused — never one per call, per cycle or per screen. A
  4,500-resident backfill is ~9,000 requests on a single token.
- **The token is replaced only when it is within two minutes of expiring.** The margin
  exists so the refresh happens between calls, at a moment of our choosing, rather than as
  a 401 half way through creating a resident. A ninety-minute backfill therefore costs two
  tokens; an idle day costs a handful.
- **Nothing takes a token while another process holds one.** The desktop application shares
  a single token across every screen, and refuses to authenticate at all while the service
  is running — see `connectivity.interactive_client`. The lights report from the running
  engine's heartbeat instead, which costs nothing.
- A 401 on any call triggers a single re-authentication and one retry of that call. With
  the expiry margin in place this should be rare: reaching it means the token died earlier
  than its `exp` claimed, which in practice means something else authenticated against the
  same account. The client logs how much time was left, because that distinguishes "the
  token expired" from "somebody took it".
- **Reissuing the access key in the Alocity portal deactivates every other active key on the
  account.** If authentication suddenly starts failing with `error_accesskey_is_inactive`
  after previously working, that is the most likely explanation — not a code fault.

## Rate limiting

Alocity applies a documented default of 100 requests per minute per account. Rather than
discovering the limit by being rejected, the client throttles itself proactively using a
sliding sixty-second window and pauses before sending a request that would exceed it. It
also honours a real 429 by waiting for `Retry-After` and retrying, in case the limit is hit
anyway — for example because another integration shares the account.

The limit is a configuration value: `alocity_api.max_requests_per_minute`.

## The retry ladder

| Failure | Response |
| --- | --- |
| Token expired (401) | Re-authenticate once, retry the call. Three attempts maximum. |
| Rate limited (429) | Wait for `Retry-After`, then retry. Three attempts maximum. |
| Business rejection (`hasErrors: true`) | **Never retried.** Raised with Alocity's own event codes, logged, and the cycle continues with the next resident. |
| Gateway/server error, or a non-JSON body | Raised the same way, with the raw response text included. |
| Connection failure | Exponential back-off, three attempts. |
| One resident fails during a sweep | Logged, retried on the next sweep. The residents after them are unaffected. |
| A resident no longer exists (`error_user_not_found`) | Recognised specifically and dropped from local tracking, rather than retried forever. |

---

## Request shapes

### Create user

```json
POST /user
{
  "email":       "resident@example.com",
  "firstName":   "Jane",
  "lastName":    "Doe",
  "phoneNumber": "+19548932884",
  "localeISO2":  "en"
}
→ payload = the new user id (GUID)
```

> **Phone format is not optional.** Alocity's validator accepts E.164 (`+19548932884`) and
> rejects the dashed NANP form (`954-893-2884`) with `error_phonenumber_invalid_format` —
> even though one page of Alocity's own documentation shows the dashed form in an example.
> This was established empirically against the live API, and is why every phone number is
> normalized on the way in. It removes an entire class of per-resident failures before they
> can happen.

Once Alocity confirms which field carries the member number, name it in
`member_number.send_to_alocity_field` and it is added to this body — no code change.

### Associate users with a group

```json
POST /group/{groupId}/users
[ "8f14e45f-ceea-467a-9f1b-2c3d4e5f6a7b" ]
```

The body is a plain array of user ids. The user record alone grants no access; group
membership is what actually opens a door.

### Create selfie invitation

```json
POST /selfie-invitation
{
  "subjectUserId": "8f14e45f-…",
  "validFrom":     "2026-08-06",
  "expiresOn":     "2026-08-13",
  "sendByEmail":   true,
  "sendByText":    true
}
```

At least one of `sendByEmail` / `sendByText` must be true — Alocity rejects an invitation
with neither, and the client refuses to send one before it reaches the network.

### Create mobile credential

```
POST /mobile-credential/{userId}      # no body required
```

### Get users

```
GET /user/page?pageNumber=1&pageSize=200
```

The payload is a plain array of user objects. Pagination metadata sits outside the payload,
so the client pages until a page returns fewer than `pageSize` results.

The full directory is re-read at the start of every cycle. That is deliberately more work
than consulting local state, and it is what lets the service recover correctly if the state
file is deleted or the installation moves to another machine: **Alocity remains the
authority on what already exists.**

---

## Known issues

### Deleted users are resurrected, and cannot be re-credentialed

Alocity's delete behaves as a **soft delete**. Creating a user afterwards with the same
email address — or a different email but the same phone number — returns the **same
internal user id** as the deleted record rather than a new one. That resurrected record then
succeeds at Create User, group association and Create Selfie Invitation every time, but
**permanently fails Create Mobile Credential** with `error_user_not_updated`, no matter how
many times it is deleted and recreated.

How thoroughly it was confirmed:

- Reproduced more than six times across two days.
- Reproduced with no application code involved at all — using raw `curl`, Python's
  standard-library `urllib`, and `requests`, each independently.
- `GET /user/page` on the affected record returns a completely normal-looking object, so
  nothing about the broken state is visible through any documented read endpoint.
- Resurrection triggers on a matching email **or** a matching phone number. Which takes
  priority when both differ has not been established.

What this application does about it: the first time a mobile-credential call fails with
`error_user_not_updated`, that id is recorded in the state file under `known_bad_user_ids`
with the reason and a timestamp. If a later Create User ever returns that same id — under
any email address — a warning is logged at creation time naming the resident and explaining
why their credential is likely to fail, and the resident is flagged in the Residents screen.

This does not repair the record; only Alocity can. What it does is turn a silent, confusing
repeat into a clear, named warning at the moment it becomes relevant.

**In practice:** a resident deleted from Alocity and later re-added — even months later,
even under a different email address, as long as the phone number matches — cannot be issued
a mobile credential again. Face enrollment still works for them; only the phone credential
is affected. There is no client-side workaround. The reliable avoidance is not to delete
residents in the first place, which is why `enable_delete_user` ships turned off.

For testing, always use a genuinely new email address **and** a new phone number together —
changing only one still resurrects the broken record. The bundled mock API reproduces this
behaviour deliberately, so the handling can be exercised without touching a real account.

### Account-wide 401 — resolved during the POC

For roughly the first twenty-four hours of testing, every endpoint except `/accesstoken`
returned HTTP 401 with a plain-text `Unauthorized access` body. This was confirmed across
three independent HTTP clients while the token's own claims showed full access
(`scopes: ["api_rw"]`, `isAdmin: true`), which established it as an account-level
permissions state on Alocity's side rather than a client-side fault. It cleared on its own.

Recorded here so that if it ever recurs the diagnosis is immediate: it is an Alocity account
issue, not something to debug in this codebase. One detail worth raising with Alocity if it
does recur is an undocumented `statusType: 2` claim present in the token, which does not
appear anywhere in the public API reference.

---

## Testing against the API without touching a real account

```bash
python -m alocity_link.tools.mock_alocity --port 8901 --seed 500 --rate-limit 100
```

A local stand-in that speaks the same envelope, the same endpoints and the same error codes
— including, deliberately, the resurrected-record defect and the 429 rate limit. Point
`alocity_api.base_url` at it and the entire product can be demonstrated and rehearsed end to
end. It is a test double, never used by the shipping pipeline.

## Handing evidence to Alocity support

The **API console** in the desktop application (and `AlocityLink.exe api` on the command line)
hits one endpoint at a time and shows the exact raw request and response — method, URL,
headers and body. "Copy both for a support ticket" puts the pair on the clipboard with the
Authorization header masked. That is the fastest way to give Alocity a reproducible example
without anyone needing to read application code.
