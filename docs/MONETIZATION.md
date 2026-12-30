# Monetization plan

Status: research and plan as of **2026-12-30**. Not legal or tax advice: the legal notes below quote
the rules and mark what stays open. Nothing here has been published, submitted or signed up for.

## Constraints

- Start capital EUR 0; every step must be free until the first income.
- The maintainer is a private hobby developer in Germany. No private address is published
  without a deliberate decision.
- Accounts, terms, tax forms, payouts and every publish or submit step are the maintainer's,
  each decided on its own.

## Honest expectation

A donation-funded desktop utility with 0 stars earns about nothing at first. In a 2022 study of
GitHub Sponsors, 80 % of 3,697 sponsored developers had 8 or fewer sponsors, median 2
([arXiv 2202.05751](https://arxiv.org/abs/2202.05751), figures from the paper's summary). Money
follows reach, and DupeFinder has no reach yet. So the plan is: **reach first, then a free donation
channel, a paid edition only if real demand shows up.** DupeFinder alone is unlikely to bring
steady income soon; it is still the cheapest bet because it costs nothing and every step is
reversible.

## Market check

### Competitors (accessed 2026-12-30 unless dated)

| Tool | Price, license | Activity | Takeaway |
|---|---|---|---|
| [Czkawka / Krokiet](https://github.com/qarmin/czkawka) | free, MIT | 12.0.2, 2026-09-09; ~37k stars | The strong free option; technical UI, its own FAQ warns that the default similarity threshold can match different images ([FAQ](https://github.com/qarmin/czkawka/blob/master/instructions/FAQ.md)) |
| [AllDup](https://www.alldup.de/) | freeware incl. companies, portable, 25 languages | release in Nov 2026 (sources disagree on number) | German freeware with many options; called cumbersome in reviews |
| [dupeGuru](https://github.com/arsenetar/dupeguru) | free, GPL-3.0 | last release 4.3.1, 2022-07-09; maintainer looking for help | Aging; users report false positives ([#1470](https://github.com/arsenetar/dupeguru/issues/1470)) |
| [digiKam](https://www.digikam.org/news/) | free, open source | 9.2.0, 2026-11-29 | Full photo manager; too much for a one-off cleanup |
| Awesome Duplicate Photo Finder, VisiPics, Anti-Twin | free | 2023, 2013, 2010 | Stale |
| [Duplicate Cleaner Pro](https://www.digitalvolcano.co.uk/dcpurchase.html) | Free edition for personal use; Pro one-off (third parties: about USD 55) | v5 | Trial capped at 100 duplicates; "slow" ([Trustpilot](https://www.trustpilot.com/review/www.duplicatecleaner.com)) |
| [Duplicate Photo Cleaner](https://www.duplicatephotocleaner.com/) | USD 39.95 | v7 | Paid, photo-specific |
| Easy Duplicate Finder | about USD 39.95 | – | 1.8/5 on Trustpilot, refund complaints (mostly 2019–2021) |
| Newcomers on GitHub | free | 2026 | Several small tools also advertise offline, undo or "never deletes" |

**Where DupeFinder stands.** "Free, offline, never deletes, undo" is no longer unique. What is
rare: a German UI written for non-technical people, every group reviewed with thumbnails,
calibrated similarity levels explained in plain words, and a pixel check that keeps edits out of
the "same photo" level. The positioning that fits: **the safe photo clean-up for people who are
afraid of losing pictures** — the family member, not the data hoarder.

**Gaps found and how they are handled**

| Gap | Why it matters | Status |
|---|---|---|
| No protected folder: the oldest copy was always kept, often the one in Downloads or WhatsApp | All major competitors have reference/protected folders; for the target user "keep the one in my archive" is the most natural wish | **Built** (PR "Nie verschieben") |
| German-only UI | Locks out winget, Reddit and AlternativeTo users; competitors offer up to 25 languages | Next: English UI chosen by Windows language |
| Unsigned PyInstaller one-file exe | SmartScreen warning; antivirus false positives can block winget listing | Keep SHA-256; submit false positives to vendors when they occur; signing costs money (rejected for now) |
| No way to say thanks | No donation can happen without a link | Only after the legal points below are settled |
| No screenshots in README | Listing sites and users decide by screenshot | Next, with generated test images only |

Not substantiated by the research: complaints about missing undo or missing German UI in
reviews. Reddit threads could not be retrieved; treat the user-complaint side as thin evidence.

### Discovery channels

| Channel | Cost | Fit now | Notes |
|---|---|---|---|
| GitHub releases (exists) | free | yes | Needs README screenshots and an English page |
| [winget](https://learn.microsoft.com/en-us/windows/package-manager/package/repository) | free (PR to microsoft/winget-pkgs) | yes, after an English UI | Automated validation and antivirus scan; a PUA flag blocks the listing |
| [Chocolatey](https://docs.chocolatey.org/en-us/community-repository/moderation/) | free | later | Human moderation, needs package upkeep |
| Scoop extras | free | no | Wants about 100 stars |
| [AlternativeTo](https://alternativeto.net/faq) | free, needs an account | yes | Listed as alternative to Czkawka, dupeGuru, Duplicate Cleaner |
| [heise download](https://www.heise.de/download/developer/join) | free | yes, German audience | Exactly the target group |
| MajorGeeks, Softpedia | free | maybe | MajorGeeks rejects about 95 %; Softpedia reportedly rejects LLM-written code (unverified) |
| PortableApps.com | free | later | Needs repackaging in their format |
| Microsoft Store | registration free for individuals ([MS Learn](https://learn.microsoft.com/en-us/windows/apps/publish/whats-new-individual-developer)) | no | EXE route needs a CA-signed installer; MSIX is read-only, which breaks "data next to the exe" |
| Reddit (r/software, r/DataHoarder, r/opensource) | free | after English UI | Read each sub's self-promotion rule first |

None of these are submitted yet; each submission is a separate decision.

## Monetization paths, ranked

| # | Path | Fees | Earns | Legal load | Verdict |
|---|---|---|---|---|---|
| 1 | **Reach first** (product + free listings) | 0 | nothing directly | none: free, non-commercial | **Do now** |
| 2 | **GitHub Sponsors** | 0 % on personal accounts ([docs](https://docs.github.com/en/sponsors/receiving-sponsorships-through-github-sponsors/about-github-sponsors-for-open-source-contributors)) | small, irregular | Impressum question open; income reporting | **Recommended donation channel**, after the legal check |
| 3 | Ko-fi | 0 % on one-off tips (reported) | small | same as 2 | Alternative with PayPal payout |
| 4 | Liberapay | no platform cut, ~3 % Stripe | small, recurring only | same as 2 | Only for recurring supporters |
| 5 | Paid "Pro" via merchant of record (Gumroad 10 % + USD 0.50, [pricing](https://gumroad.com/pricing); Paddle 5 % + USD 0.50) | 5–10 % + fixed | possible, needs demand | Gewerbe, Impressum, tax | **Not now.** MIT code means anyone can build the "Pro" part; only convenience (signed build, support) could be sold |
| 6 | Microsoft Store paid app | 15 % with Microsoft commerce (reported) | possible | business account → DSA trader, address public | **No.** Signing or MSIX needed; address goes public |

Lemon Squeezy is reported closed to new sellers; not planned.

## German law per path

The rules as read on 2026-12-30. Points marked **open** need a short question to the Finanzamt or
the IHK — before money flows, not after.

**Impressum, § 5 DDG** ([text](https://www.gesetze-im-internet.de/ddg/__5.html)). Required for
"geschäftsmäßige, in der Regel gegen Entgelt angebotene digitale Dienste": name, a summonable
address and an e-mail.
- A free open-source project without payment links: generally not geschäftsmäßig (IHK fact sheets:
  private pages are exempt). **No Impressum needed today.**
- A donation link alone: **open** — no court ruling or authority found.
- Selling anything (paid Pro, Store app): Impressum required.
- Address: a P.O. box is not enough (OLG München 29 U 8/17, 2017, old TMG). A paid c/o or
  Impressum service costs money; a free alternative is not known. This is the main reason to stay
  with path 1 until that is decided.

**Gewerbe, § 14 GewO** ([text](https://www.gesetze-im-internet.de/gewo/__14.html)). Selling
software online is treated as a trade; registration costs a fee set by the town
(amount not checked). Pure donations without consideration are not a trade sale; **open** whether a
continuous donation-funded activity counts as one. → Needed for paths 5 and 6, not for 1–4 as far
as found.

**VAT, § 19 UStG** ([text](https://www.gesetze-im-internet.de/ustg_1980/__19.html)). Small-business
rule: previous year up to EUR 25,000 and current year up to EUR 100,000 → no VAT. A merchant of
record (Gumroad, Paddle) handles VAT towards buyers abroad.

**Income tax on donations.** **Open** how the Finanzamt classifies them. If seen as payment for a
service (§ 22 Nr. 3 EStG, [text](https://www.gesetze-im-internet.de/estg/__22.html)): tax-free
below EUR 256 a year, fully taxable from 256. If seen as a gift: gift-tax allowance EUR 20,000.
If tied to a profit-seeking activity: business income.

**Other income rules.** Anyone receiving social benefits has to report every income, donations
included; check the rules that apply before the first payment arrives.

## Work without any account

1. Product: protected folder (done), English UI, README screenshots from generated test images,
   a short English landing section, keep CPU use moderate.
2. Prepare, not submit: winget manifest, AlternativeTo and heise texts, a `FUNDING.yml` draft,
   an "Unterstützen" link in the app that stays hidden until a URL is configured.
3. Keep this file current: competitor releases, rule changes.

## Steps that need the maintainer

1. Decide the address question (Impressum) and, before the first donation link, ask the
   Finanzamt how donations count.
2. Approve each release tag and each listing submission (winget PR, AlternativeTo, heise).
3. Create the donation account (GitHub Sponsors: Stripe Connect, W-8BEN, bank account) and accept
   its terms.

## Next step

Release 1.6.0 with the protected folder, then an English UI, then the winget submission.
