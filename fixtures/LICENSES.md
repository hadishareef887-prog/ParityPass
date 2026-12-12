# COBOL Fixtures & Tooling Licenses

All COBOL sample programs and input datasets in `fixtures/` are **100% synthetic and original works** authored specifically for **ParityPass** (Team Nexus, CODERED'26), containing zero proprietary, client, or third-party confidential code.

## Sample Modules

| File | Description | Author / Provenance | License |
|------|-------------|---------------------|---------|
| `fixtures/inv_fee/INV-FEE.cbl` | Synthetic Invoice Late-Fee Calculator (`R-01` to `R-05`: validation, standard/priority fee thresholds, escalation surcharge, fee cap, canonical output) | Team Nexus (original synthetic work) | MIT |
| `fixtures/inv_fee/inputs_baseline.json` | Synthetic baseline test inputs for `INV-FEE.cbl` | Team Nexus (original synthetic work) | MIT |
| `fixtures/inv_fee/inputs_invalid.json` | Synthetic invalid/malformed test inputs for `INV-FEE.cbl` | Team Nexus (original synthetic work) | MIT |
| `fixtures/tier_disc/TIER-DISC.cbl` | Synthetic Tiered Order Discount & Rounding module (explicitly contrasts COBOL truncation vs `ROUNDED` and threshold boundaries) | Team Nexus (original synthetic work) | MIT |
| `fixtures/tier_disc/inputs_baseline.json` | Synthetic baseline test inputs for `TIER-DISC.cbl` | Team Nexus (original synthetic work) | MIT |

## External Compiler & Coverage Tooling (Not Redistributed in Git)

- **GnuCOBOL (`cobc`)** — Free software COBOL compiler (GPL / LGPL runtime; Arnold Trembley Windows MinGW NODB build without Oracle BDB).
- **JaCoCo (`org.jacoco.agent`, `org.jacoco.cli` v0.8.12)** — Java Code Coverage Library downloaded from Maven Central (`repo1.maven.org`), licensed under **Eclipse Public License 2.0 (EPL-2.0)**.
- **Microsoft Build of OpenJDK 21** — Java 21 runtime & compiler, licensed under **GPLv2 with Classpath Exception**.
