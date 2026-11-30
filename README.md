# Mena Medical

**An open-source, offline-first emergency first-aid reference.**

Mena Medical helps people find reliable first-aid guidance while professional help is on the way, including when phone or internet service is down. It runs on ordinary computers, needs no account or internet connection, and is fully open at every layer that shapes what it tells a person: the application, decision engine, knowledge schema, retrieval, and model integration. Optional AI features use openly available model weights under compatible licenses.

> **Important:** Mena Medical is in early development and is **not clinically validated. Do not use it for real emergencies.** It is not a diagnostic tool and does not replace emergency services or a qualified medical professional. In an emergency, contact local emergency services if you can.

---

## Why open source

Openness is fundamental to the project's safety, accessibility, and long-term viability.

- **Medical professionals** must be able to inspect and challenge its decision pathways.
- **Developers** must be able to audit its implementation, improve accessibility, translate its resources, and adapt it to local conditions.
- **Humanitarian organizations and communities** must be able to distribute and maintain it independently.

If the project became proprietary, communities could become dependent on a single vendor for access to potentially lifesaving information. Independent auditing would become more difficult, and financial or infrastructure barriers could exclude precisely the populations the software is intended to serve.

## Built to keep working

Mena Medical is designed so that its continued operation does not depend on its original organization, a commercial AI provider, or any centrally operated service remaining available.

- **Offline by design.** Once installed, it works with no network connection.
- **Reference first.** Core guidance is available immediately, without waiting on AI.
- **AI is optional.** Any AI assistance runs locally on open-weight models and stays subordinate to reviewed guidance.
- **No accounts, no telemetry.** It doesn't collect or send your data.
- **Self-contained.** Everything it needs lives in a single portable folder.

## Safety principles

- Guidance is drawn from reviewed sources, with provenance for every instruction.
- Clinical content requires qualified review before it is enabled in any release.
- The software never presents an assessment as proof that someone is safe.
- When information is missing or uncertain, it says so and points to qualified help.

## Project status

Early development. Features, formats, and interfaces will change. Any content in development builds is placeholder material and is not medical guidance.

## Contributing

Contributions are welcome from clinicians, developers, translators, accessibility specialists, and humanitarian practitioners. Please open an issue to discuss significant changes before starting work, and report clinical safety concerns as issues so they can be prioritized.

Never include real patient data in issues, pull requests, logs, or test files.

## Security

Please report security vulnerabilities privately rather than in a public issue.

## License

Mena Medical's code is licensed under the [Apache License 2.0](LICENSE). Third-party model weights and content sources are covered by their own licenses.
