# Credits and licences

## Statement

- **The UI was written fresh** for this project, during the event. That covers the React components, the styles, the hall map, the icons and the favicon.
- **No code was copied** from the aero-ease repositories or from any other project. Nothing was forked or imported from another repository.
- **Every dependency** below is used as a library or tool, under its own licence, and installed by `npm` or `pip`. None of their code is pasted into this repository.
- **The sample data is synthetic.** `scripts/generate_sample_event.py` (seed 2026) builds the 400 guests from random combinations of common first names and surnames. No real person is described.
- **This project's own code** is under the MIT licence ([LICENSE](../LICENSE)).

How the licences below were checked, on 20 December 2026:

- npm packages: from each installed package's `package.json` in `frontend/node_modules`. All 112 installed packages matched `frontend/package-lock.json`. The lockfile's other 46 entries are optional builds for other platforms, not installed here; their licences come from the lockfile.
- Python packages: from the installed metadata in `backend/.venv` (`importlib.metadata`).
- asl-validator: from its `package.json` in the npx cache.
- GitHub Actions and the SAM CLI: from GitHub's licence API for each repository.
- Docker images: from the licence files inside each image.

## What ships to users

| Where | What ships | Licence |
|---|---|---|
| The web page (`frontend/dist`) | This project's code, and `react` 19.3.1, `react-dom` 19.3.1 and `scheduler` 0.28.0 (a dependency of `react-dom`) | MIT |
| The Lambda functions | Only this project's code from `backend/src`: `sam build` finds no requirements file and adds no packages | MIT |
| At run time on Lambda (once deployed) | The Python 3.12 standard library and boto3, both provided by the Lambda runtime | PSF License; Apache-2.0 |

## Direct dependencies

### Frontend (`frontend/package.json`)

| Package | Version | Licence | Used for |
|---|---|---|---|
| `react` | 19.3.1 | MIT | The page |
| `react-dom` | 19.3.1 | MIT | The page |
| `@playwright/test` | 1.66.1 | Apache-2.0 | End-to-end tests, the recorded demo runs, the screenshots |
| `@testing-library/jest-dom` | 8.0.0 | MIT | Test assertions |
| `@testing-library/react` | 16.3.3 | MIT | Component tests |
| `@testing-library/user-event` | 14.6.15 | MIT | Simulated clicks and typing in tests |
| `@types/node` | 22.20.8 | MIT | Type definitions |
| `@types/react` | 19.3.4 | MIT | Type definitions |
| `@types/react-dom` | 19.3.0 | MIT | Type definitions |
| `@vitejs/plugin-react` | 6.3.1 | MIT | Vite's React support |
| `jsdom` | 29.1.1 | MIT | A browser DOM for unit tests |
| `typescript` | 7.1.2 | Apache-2.0 | Type-checking |
| `vite` | 8.4.4 | MIT | Dev server and production build |
| `vitest` | 5.1.2 | MIT | Unit tests |

### Backend (`backend/requirements-dev.txt`)

Development and test tools only; none of them ships in the Lambda functions.

| Package | Version | Licence | Used for |
|---|---|---|---|
| `pytest` | 9.2.0 | MIT | Tests |
| `pytest-cov` | 7.1.0 | MIT | Coverage gates |
| `boto3` | 1.45.5 | Apache-2.0 | The DynamoDB and Step Functions adapters (the Lambda runtime provides its own copy) |
| `moto` | 5.2.7 | Apache-2.0 | DynamoDB and Step Functions mocks in tests |
| `PyYAML` | 6.0.5 | MIT | Reading `template.yaml` in tests |
| `cfn-lint` | 1.64.0 | MIT-0 | Template validation |

## Tools

| Tool | Version | Licence | Used for |
|---|---|---|---|
| AWS SAM CLI | 1.175.0 | Apache-2.0 | `sam validate --lint`, `sam build`, `sam local start-api` |
| asl-validator (run with `npx`) | 4.0.0 | Apache-2.0 | Validating the two state machine definitions |
| `amazon/dynamodb-local` (Docker image) | 3.3.2 | Amazon DynamoDB Local License Agreement (`LICENSE.txt` in the image), with `THIRD-PARTY-LICENSES.txt` | The local database |
| `public.ecr.aws/lambda/python` (Docker image, pulled by sam local) | 3.12-arm64, 3.12-rapid-arm64 | AWS Lambda base images: Apache-2.0 (GitHub `aws/aws-lambda-base-images`), with `THIRD-PARTY-LICENSES.txt` in the image | Running the Lambda handlers locally |
| `amazon/aws-stepfunctions-local` (Docker image) | latest | The AWS Customer Agreement (`LICENSE.txt` in the image), with `NOTICE.txt` and `third_party_licenses` | The optional local state machine run |
| Python | 3.12 | PSF License | The backend |
| Node.js | 22 | MIT | The frontend tools |

### GitHub Actions (`.github/workflows/ci.yml`)

| Action | Licence |
|---|---|
| `actions/checkout@v7` | MIT |
| `actions/setup-python@v7` | MIT |
| `actions/setup-node@v7` | MIT |
| `aws-actions/setup-sam@v3` | Apache-2.0 |
| `actions/upload-artifact@v7` | MIT |

## Fonts

No font files ship, and the page downloads no fonts. It names system font stacks, and each browser uses whichever of these fonts its device already has:

- Text: `system-ui, -apple-system, 'Segoe UI', Roboto, 'Noto Sans', sans-serif`
- Headings and large figures: `ui-serif, 'Iowan Old Style', 'Palatino Linotype', Palatino, Georgia, serif`
- Code and ids: `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`

One layout test switches the page to Verdana, or DejaVu Sans where Verdana is missing, to check that the layout survives a wide font. Those fonts come from the test machine and are not part of the repository.

## Icons and images

- **Icons:** `frontend/src/components/Icon.tsx`, line icons drawn for this app on a 24 × 24 grid from plain lines, circles and short paths. The snowflake's arms are computed in code. No icon library or icon font is used.
- **Favicon:** an inline SVG in `frontend/index.html`, an amber disc with a cream centre, drawn for this app.
- **Hall map and floor plan:** drawn in SVG by the app's own components, from the tables' coordinates in the sample.
- **Screenshots** (`docs/screenshots/`): taken of this app, with the synthetic sample.

## Every installed package

Generated from the installed metadata described above.

<details>
<summary>Frontend: all 158 packages in <code>frontend/package-lock.json</code></summary>

By licence: MIT 107, Apache-2.0 29 (TypeScript's 21 platform builds, Playwright, and others), MPL-2.0 12 (`lightningcss`, a CSS tool Vite depends on, and its 11 platform builds), MIT-0 2, BSD-2-Clause 2, BSD-3-Clause 2, ISC 2, BlueOak-1.0.0 1 (`lru-cache`), CC0-1.0 1 (`mdn-data`). Only `react`, `react-dom` and `scheduler` ship in the page.

| Package | Version | Licence | Note |
|---|---|---|---|
| `@adobe/css-tools` | 4.5.0 | MIT |  |
| `@asamuzakjp/css-color` | 5.1.11 | MIT |  |
| `@asamuzakjp/dom-selector` | 7.1.1 | MIT |  |
| `@asamuzakjp/generational-cache` | 1.0.1 | MIT |  |
| `@asamuzakjp/nwsapi` | 2.3.9 | MIT |  |
| `@babel/code-frame` | 7.29.20 | MIT |  |
| `@babel/helper-validator-identifier` | 7.29.20 | MIT |  |
| `@babel/runtime` | 7.29.20 | MIT |  |
| `@bramus/specificity` | 2.4.6 | MIT |  |
| `@csstools/color-helpers` | 6.1.3 | MIT-0 |  |
| `@csstools/css-calc` | 3.4.4 | MIT |  |
| `@csstools/css-color-parser` | 4.2.8 | MIT |  |
| `@csstools/css-parser-algorithms` | 4.0.3 | MIT |  |
| `@csstools/css-syntax-patches-for-csstree` | 1.1.17 | MIT-0 |  |
| `@csstools/css-tokenizer` | 4.0.3 | MIT |  |
| `@exodus/bytes` | 1.16.0 | MIT |  |
| `@jridgewell/resolve-uri` | 3.1.3 | MIT |  |
| `@jridgewell/sourcemap-codec` | 1.6.0 | MIT |  |
| `@jridgewell/trace-mapping` | 0.3.31 | MIT |  |
| `@oxc-project/types` | 0.163.0 | MIT |  |
| `@playwright/test` | 1.66.1 | Apache-2.0 |  |
| `@rolldown/binding-android-arm-eabi` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-android-arm64` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-darwin-arm64` | 1.5.1 | MIT |  |
| `@rolldown/binding-darwin-x64` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-freebsd-x64` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-arm-gnueabihf` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-arm64-gnu` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-arm64-musl` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-ppc64-gnu` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-s390x-gnu` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-x64-gnu` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-linux-x64-musl` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-openharmony-arm64` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-wasm32-wasi` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-win32-arm64-msvc` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/binding-win32-x64-msvc` | 1.5.1 | MIT | optional, for another platform; licence from the lockfile |
| `@rolldown/pluginutils` | 1.1.2 | MIT |  |
| `@testing-library/dom` | 10.4.2 | MIT |  |
| `@testing-library/jest-dom` | 8.0.0 | MIT |  |
| `@testing-library/react` | 16.3.3 | MIT |  |
| `@testing-library/user-event` | 14.6.15 | MIT |  |
| `@types/aria-query` | 5.0.4 | MIT |  |
| `@types/chai` | 5.2.3 | MIT |  |
| `@types/deep-eql` | 4.0.2 | MIT |  |
| `@types/estree` | 1.0.11 | MIT |  |
| `@types/node` | 22.20.8 | MIT |  |
| `@types/react` | 19.3.4 | MIT |  |
| `@types/react-dom` | 19.3.0 | MIT |  |
| `@typescript/typescript-aix-ppc64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-android-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-darwin-arm64` | 7.1.2 | Apache-2.0 |  |
| `@typescript/typescript-darwin-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-freebsd-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-freebsd-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-arm` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-loong64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-mips64el` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-ppc64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-riscv64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-s390x` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-linux-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-netbsd-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-netbsd-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-openbsd-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-openbsd-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-sunos-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-win32-arm64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@typescript/typescript-win32-x64` | 7.1.2 | Apache-2.0 | optional, for another platform; licence from the lockfile |
| `@vitejs/plugin-react` | 6.3.1 | MIT |  |
| `@vitest/mocker` | 5.1.2 | MIT |  |
| `@vitest/spy` | 5.1.2 | MIT |  |
| `ansi-regex` | 5.0.1 | MIT |  |
| `ansi-styles` | 5.2.0 | MIT |  |
| `aria-query` | 5.3.0 | Apache-2.0 |  |
| `assertion-error` | 2.0.1 | MIT |  |
| `bidi-js` | 1.1.0 | MIT |  |
| `chai` | 6.3.0 | MIT |  |
| `css-tree` | 3.2.1 | MIT |  |
| `css.escape` | 1.5.1 | MIT |  |
| `csstype` | 3.2.4 | MIT |  |
| `data-urls` | 7.0.0 | MIT |  |
| `decimal.js` | 10.6.0 | MIT |  |
| `dequal` | 2.0.3 | MIT |  |
| `detect-libc` | 2.1.2 | Apache-2.0 |  |
| `dom-accessibility-api` | 0.6.3 | MIT |  |
| `dom-accessibility-api` | 0.5.16 | MIT |  |
| `entities` | 9.0.0 | BSD-2-Clause |  |
| `es-module-lexer` | 2.3.2 | MIT |  |
| `estree-walker` | 3.0.3 | MIT |  |
| `expect-type` | 1.4.0 | Apache-2.0 |  |
| `fdir` | 6.5.0 | MIT |  |
| `fsevents` | 2.3.3 | MIT |  |
| `html-encoding-sniffer` | 6.0.0 | MIT |  |
| `indent-string` | 4.0.0 | MIT |  |
| `is-potential-custom-element-name` | 1.0.1 | MIT |  |
| `js-tokens` | 4.0.0 | MIT |  |
| `jsdom` | 29.1.1 | MIT |  |
| `lightningcss` | 1.33.0 | MPL-2.0 |  |
| `lightningcss-android-arm64` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-darwin-arm64` | 1.33.0 | MPL-2.0 |  |
| `lightningcss-darwin-x64` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-freebsd-x64` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-linux-arm-gnueabihf` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-linux-arm64-gnu` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-linux-arm64-musl` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-linux-x64-gnu` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-linux-x64-musl` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-win32-arm64-msvc` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lightningcss-win32-x64-msvc` | 1.33.0 | MPL-2.0 | optional, for another platform; licence from the lockfile |
| `lru-cache` | 11.6.3 | BlueOak-1.0.0 |  |
| `lz-string` | 1.5.0 | MIT |  |
| `magic-string` | 1.5.1 | MIT |  |
| `mdn-data` | 2.27.1 | CC0-1.0 |  |
| `min-indent` | 1.0.1 | MIT |  |
| `nanoid` | 3.3.20 | MIT |  |
| `napi-windows-process-start-time` | 0.1.0 | MIT | optional, for another platform; licence from the lockfile |
| `obug` | 3.0.0 | MIT |  |
| `parse5` | 8.1.1 | MIT |  |
| `picocolors` | 1.1.1 | ISC |  |
| `picomatch` | 4.0.7 | MIT |  |
| `playwright` | 1.66.1 | Apache-2.0 |  |
| `playwright-core` | 1.66.1 | Apache-2.0 |  |
| `postcss` | 8.5.35 | MIT |  |
| `pretty-format` | 27.5.1 | MIT |  |
| `punycode` | 2.3.1 | MIT |  |
| `react` | 19.3.1 | MIT | ships in the page |
| `react-dom` | 19.3.1 | MIT | ships in the page |
| `react-is` | 17.0.2 | MIT |  |
| `redent` | 3.0.0 | MIT |  |
| `require-from-string` | 2.0.2 | MIT |  |
| `rolldown` | 1.5.1 | MIT |  |
| `saxes` | 6.0.0 | ISC |  |
| `scheduler` | 0.28.0 | MIT | ships in the page |
| `source-map-js` | 1.3.0 | BSD-3-Clause |  |
| `std-env` | 4.3.0 | MIT |  |
| `strip-indent` | 3.0.0 | MIT |  |
| `symbol-tree` | 3.2.4 | MIT |  |
| `tinybench` | 6.2.5 | MIT |  |
| `tinyexec` | 1.6.0 | MIT |  |
| `tinyglobby` | 0.2.17 | MIT |  |
| `tldts` | 7.6.9 | MIT |  |
| `tldts-core` | 7.6.9 | MIT |  |
| `tough-cookie` | 6.1.1 | BSD-3-Clause |  |
| `tr46` | 6.0.0 | MIT |  |
| `typescript` | 7.1.2 | Apache-2.0 |  |
| `undici` | 7.30.5 | MIT |  |
| `undici-types` | 6.21.0 | MIT |  |
| `vite` | 8.4.4 | MIT |  |
| `vitest` | 5.1.2 | MIT |  |
| `w3c-xmlserializer` | 5.0.0 | MIT |  |
| `webidl-conversions` | 8.0.1 | BSD-2-Clause |  |
| `whatwg-mimetype` | 5.0.0 | MIT |  |
| `whatwg-url` | 16.0.1 | MIT |  |
| `why-is-node-running` | 3.2.1 | MIT |  |
| `xml-name-validator` | 5.0.0 | Apache-2.0 |  |
| `xmlchars` | 2.2.0 | MIT |  |

</details>

<details>
<summary>Backend: all 40 packages in <code>backend/.venv</code>, besides this project's own</summary>

| Package | Version | Licence | Note |
|---|---|---|---|
| `antlr4-python3-runtime` | 4.13.2 | BSD |  |
| `boto3` | 1.45.5 | Apache-2.0 | direct (requirements-dev.txt) |
| `botocore` | 1.45.5 | Apache-2.0 |  |
| `certifi` | 2026.11.20 | MPL-2.0 |  |
| `cffi` | 2.1.1 | MIT-0 |  |
| `cfn-lint` | 1.64.0 | MIT-0 | direct (requirements-dev.txt) |
| `charset-normalizer` | 3.5.3 | MIT |  |
| `coverage` | 7.18.0 | Apache-2.0 |  |
| `cryptography` | 51.0.1 | Apache-2.0 OR BSD-3-Clause |  |
| `docker` | 7.2.0 | Apache-2.0 |  |
| `idna` | 3.22 | BSD-3-Clause |  |
| `iniconfig` | 2.3.1 | MIT |  |
| `jmespath` | 1.1.0 | MIT |  |
| `jsonpatch` | 1.49 | BSD-3-Clause |  |
| `jsonpath-ng` | 1.18.0 | Apache-2.0 |  |
| `jsonpointer` | 3.12 | BSD-3-Clause |  |
| `MarkupSafe` | 3.0.4 | BSD-3-Clause |  |
| `moto` | 5.2.7 | Apache-2.0 | direct (requirements-dev.txt) |
| `mpmath` | 1.3.0 | BSD |  |
| `networkx` | 3.7 | BSD-3-Clause |  |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause |  |
| `pip` | 26.3.1 | MIT |  |
| `pluggy` | 1.7.0 | MIT |  |
| `py-partiql-parser` | 0.6.3 | MIT |  |
| `pycparser` | 3.12 | BSD-3-Clause |  |
| `Pygments` | 2.21.0 | BSD-2-Clause |  |
| `pytest` | 9.2.0 | MIT | direct (requirements-dev.txt) |
| `pytest-cov` | 7.1.0 | MIT | direct (requirements-dev.txt) |
| `python-dateutil` | 4.0.0 | BSD-3-Clause |  |
| `PyYAML` | 6.0.5 | MIT | direct (requirements-dev.txt) |
| `regex` | 2026.12.19 | Apache-2.0 AND CNRI-Python |  |
| `requests` | 2.34.2 | Apache-2.0 |  |
| `responses` | 0.26.3 | Apache-2.0 |  |
| `s3transfer` | 0.19.4 | Apache-2.0 |  |
| `sympy` | 1.14.0 | BSD |  |
| `typing_extensions` | 4.16.0 | PSF-2.0 |  |
| `tzdata` | 2026.6 | Apache-2.0 |  |
| `urllib3` | 2.8.1 | MIT |  |
| `Werkzeug` | 3.1.9 | BSD-3-Clause |  |
| `xmltodict` | 1.1.1 | MIT |  |

</details>
