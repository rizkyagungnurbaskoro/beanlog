# BeanLog and Brew Bench closed beta: privacy notice and terms

**Draft for the owner's review (Proposed).** This is a plain-language description of what the beta
does with your data. It is not legal advice and makes no claim of compliance with any law or
regulation; the owner decides the final wording and whether a lawyer should review it before more
than a handful of friends use it. Items in `[BRACKETS]` are placeholders the owner must fill in.

## Who runs this
BeanLog and Brew Bench are a private, invitation-only beta run by `[OWNER NAME]`, a hobbyist, on
a server `[OWNER: hosting provider and country, once chosen]`. Contact: `[OWNER CONTACT E-MAIL]`.

## What the beta stores about you
| Data | Why | Notes |
|---|---|---|
| E-mail address, display name | sign in, and to reach you about the beta | the e-mail is not verified |
| Password | sign in | stored only as an Argon2id hash; the operator cannot read it |
| Your coffees, roasters, bags, brews, ratings, tasting notes, recipes, equipment | the product | everything you enter |
| Photos you upload | the product | location and device metadata (EXIF/GPS/XMP) is removed on upload; pictures taken with the app's old versions or other tools may still show what they show |
| Sign-in sessions and a short security log (event types and times) | keep your account safe | no passwords or tokens in the log; no IP address is kept in the audit log |
| Feedback you send (text, app version, platform, optional screenshot) | improve the beta | do not put secrets in it; kept until you delete your account, which deletes your feedback and screenshots too (backups excepted, as above), and included in your export |
| Brew Bench on your phone | the app keeps its own copy of your brews and a queue of unsent changes | removed when you delete the app |

**Not collected:** advertising or analytics identifiers, location, contacts, third-party tracking SDKs.
The server's web host sees your IP address in its normal access logs `[OWNER: confirm provider log policy]`.

## Who can see it
Only you in the app. The operator can technically read the database (that is how a hobby server
works) and promises to look only when fixing a problem you reported. Nothing is sold or shared.

## Keeping and deleting
- Your data is kept while your account exists.
- **Export:** ask the operator for a copy; you receive one JSON file and your photos.
- **Delete:** ask the operator `[OWNER CONTACT E-MAIL]`; the account and everything in it are deleted
  within `[OWNER: e.g. 14]` days. Backups made before the deletion keep a copy until they rotate out
  (the schedule keeps daily backups for 7 days, weekly for 4 weeks and monthly for 3 months, so at most
  about 3 months). Deleting the app from your phone removes only the phone's copy.
- When the beta ends the operator will tell you and offer an export before deleting the server.

## Beta terms
1. **Invitation only**, personal and non-commercial use. Do not share your invite or account.
2. **It can break and lose data.** There is no guarantee of availability, accuracy or backup recovery.
   Keep your own notes of anything you cannot afford to lose. The server may be restarted or taken
   offline without notice.
3. Coffee guidance (recipes, ratios, freshness and stock figures) is a convenience, not advice.
4. You can stop at any time; the operator can end an account (for example for abuse or security).
5. Be reasonable: no attempts to access other people's data or to overload the service.
6. Report problems and ideas with the in-app feedback or to `[OWNER CONTACT E-MAIL]`. Security
   problems: please e-mail instead of posting publicly.
7. These terms may change during the beta; you will be told in the app or by e-mail.

## For App Store review (TestFlight)
`[OWNER: privacy policy URL]` is required for external TestFlight testing; publish this text (after
review) at a stable HTTPS address. In App Store Connect "App Privacy" the data types are: Email Address and
Other User Content, linked to the user, used for app functionality, not used for tracking (the same as
`PrivacyInfo.xcprivacy` in the app).
