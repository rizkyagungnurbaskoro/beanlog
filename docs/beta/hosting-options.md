# Beta hosting: provider comparison and owner provisioning checklist

**Prices are indicative and unverified.** They come from third-party pages found on 2026-12-12 and must be
checked on each provider's own site before buying. Nothing has been purchased or registered.

## Sizing (to be replaced by measured load, M7)
BeanLog Core is limited to 384 MiB / 0.5 CPU today and runs one worker; PostgreSQL for 3-5 users needs
roughly 256-512 MiB; Caddy and the Atlas controller are small. **2 vCPU / 4 GB RAM / 40 GB disk** has
generous headroom; a 2 GB plan may suffice and should be tested in the rehearsal before choosing. Photos
are capped at 10 MB each and 10 per coffee.

## Singapore options (2 vCPU / 4 GB shared)
| Provider | Indicative price | Notes |
|---|---|---|
| DigitalOcean (SGP1) | about US$24 / month | Basic droplet; simple firewall and snapshots |
| Linode / Akamai (Singapore) | about US$24 / month | |
| Vultr (Singapore, High Frequency) | about US$24 / month | |
| Hetzner (Singapore, CPX22) | about EUR 26 / month (third-party review; prices changed in 2026) | the cheaper CX/CAX plans are EU only |
Sources checked: [Hetzner Singapore](https://www.hetzner.com/cloud-singapore/), [Bitdoze Hetzner review](https://www.bitdoze.com/hetzner-cloud-review/),
[DigitalOcean pricing](https://digitalocean.com/pricing/droplets), [Valebyte Singapore comparison](https://valebyte.com/en/blog/singapore-vps-vultr-vs-linode-vs-valebyte/).
**Recommendation (Proposed):** any of the four is fine; choose the one you can pay for and recover access to
without effort. Budget about **US$25 / month** plus a domain (about US$10-15 / year) and, optionally, off-server
backup storage (a few dollars a month). Apple Developer Program: US$99 / year (check Apple's page).

## What the owner provisions (nothing is done without your approval)
1. **Server:** Ubuntu 24.04 LTS, 2 vCPU, 4 GB RAM, 40+ GB disk, in Singapore, IPv4. Add your SSH public key.
2. **Domain:** one name you control (for example `beta.<yourdomain>`); an A record to the server's IPv4 address.
3. **Provider firewall:** inbound 22 (SSH, ideally your own IP only), 80 and 443; everything else closed.
4. **Off-server backup target:** an encrypted bucket or a second machine that is not the server.
5. **E-mail:** none needed for the beta (operator-assisted recovery). Do not connect a paid mailer yet.
6. **Apple:** Developer Program membership, an App Store Connect app record for the beta bundle id,
   TestFlight external-testing review contact details, and a published privacy policy URL.

## What I deliver for it (in progress; see `docs/beta-readiness.md`)
A reproducible spec set (Atlas app specs, Caddy configuration, PostgreSQL role bootstrap, backup scripts),
a firewall script, a first-boot checklist, a rollback procedure and a restore drill, all rehearsed on a
disposable local Linux environment first.
