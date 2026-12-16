# 0002 - Support link instead of in-app payments

## Decision

Downlink is free. An optional "Buy me a coffee" button opens an external https page in the system browser. The address is read from `supportUrl` in `electron/app-config.json`; when it is empty or not https, the button is hidden.

## Reason

- The app never sees, stores or transmits payment data, so no card data enters its scope.
- The page, its processor and its compliance belong to the donation platform.
- The address is configuration, not code, so it can change without touching the interface.

## Threat model (STRIDE)

- Spoofing and tampering: the address is read by the main process from a file packaged inside the app; the interface cannot supply or change it.
- Injection: the interface can only ask the main process to open the configured address; it passes no URL. Only `https:` is accepted.
- Information disclosure: nothing about the user or their downloads is sent; the link carries no identifiers.
- Denial of service, repudiation, elevation: no new surface; no new engine endpoint.

## Alternatives rejected

- In-app card form: puts card data in scope (PCI DSS) and needs a backend and legal review.
- Embedded checkout page in the window: loads third-party scripts into the app origin.
- Hardcoded address in the interface: cannot be changed without a release and breaks the no-hardcoded-URLs rule.
