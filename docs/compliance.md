# Compliance

## Personal and financial data

- Downlink stores no accounts and sends no telemetry. History and settings stay in the local profile; `cookies.txt` stays in the per-user data folder with owner-only permissions where the system supports them.
- Downlink handles no payments. The optional support button opens an external donation page (see `docs/adr/0002-support-link.md`); card data is handled only by that page's processor, so PCI DSS scope for Downlink is none.
- Cookie files contain the user's sign-in sessions. They are processed locally, never uploaded, and the user can replace or delete them at any time.

## Needs legal review before release

- Taking donations: check the terms of the donation platform for software that downloads third-party video, and local tax rules for the income.
- Distribution: the app downloads content from third-party sites; the owner is responsible for the copyright terms that apply to users in each market. The README states the responsible-use position.
