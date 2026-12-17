# hostherd/deploy

A GitHub Action that builds your static website on every push, checks it, and publishes it to your [HostHerd](https://hostherd.com) server.

- **No secrets to copy.** GitHub proves to HostHerd which repository and branch a run comes from (an [OIDC token](https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/about-security-hardening-with-openid-connect), a short-lived signed statement from GitHub). Nothing is stored in your repository.
- **Branches and domains live in HostHerd's portal.** It decides which branch publishes which environment (production, staging...).
- **Builds run on GitHub,** never on your server.

## The workflow

Save this as `.github/workflows/hostherd.yml`:

```yaml
# Builds and checks every push and pull request; publishes the branches connected in HostHerd.
name: HostHerd
on: [push, pull_request, workflow_dispatch]
permissions:
  contents: read
  id-token: write # GitHub's signed proof of this repository and branch, for HostHerd
concurrency:
  group: hostherd-${{ github.ref }}
  cancel-in-progress: true
jobs:
  deploy:
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: hostherd/deploy@v1 # docs: https://github.com/hostherd/deploy
        with:
          site: <your site id> # site_..., on the site's page in HostHerd's portal
```

Replace `<your site id>` with your site's id: `site_` and 16 lower-case letters and digits 2 to 7 (`^site_[a-z2-7]{16}$`). It is on the site's page in HostHerd's portal (your server, then Sites). An AI agent that registers the site gets it too. The id isn't a secret: it tells HostHerd which registered site this repository's runs publish, and only runs from the repository registered for that site are accepted.

To pin the action as tightly as `actions/checkout`, replace `v1` with the commit the `v1` tag points at, followed by `# v1`. Dependabot and Renovate then keep it current.

## What each run does

1. **Reads the site's settings:** `hostherd.yaml` if there is one, and detects the rest (below).
2. **Asks HostHerd** which environment this branch publishes to. Only pushes and manual runs (**Actions › HostHerd › Run workflow**) ask.
3. **Builds** the site with that environment's public values (`environments.<name>.env`). A run that publishes nowhere builds with production's.
4. **Checks** the result (below), stamps it with `/.well-known/hostherd.json` (its release, commit and environment), and packs it.
5. **Uploads** it, only if HostHerd said the branch is connected.
6. **Waits** until your server serves it (at most about 4 minutes), then shows its address in the run's summary. If the server can't put it live, the run fails with the server's reason.

If someone has held the environment at an older release in HostHerd's portal (after a rollback, say), the run doesn't wait: it ends green with a notice, "This environment is held at r... since ...; this release goes live when someone resumes it in the portal."

These runs build and check only, and say why in the run's summary:

- pull requests (including those from forks, which get no token from GitHub);
- branches that aren't connected in HostHerd's portal;
- other triggers (schedules and so on), and forks of your repository.

So a pull request tells you whether a change would publish cleanly before you merge it.

## What HostHerd detects

Without `hostherd.yaml`, or with one that leaves `build` out:

| The repository has | Build command | Publishes | Cached for a year |
| --- | --- | --- | --- |
| `next` in package.json, and `output: 'export'` in `next.config.*` | install, then `run build` | `out/` | `/_next/static/*` |
| `astro` (without a server adapter) | install, then `run build` | `dist/` | `/_astro/*` |
| `@sveltejs/kit` with `@sveltejs/adapter-static` | install, then `run build` | `build/` | `/_app/immutable/*` |
| `react-scripts` (Create React App) | install, then `run build` | `build/` | `/static/*` |
| `vite`, and `index.html` at the root | install, then `run build` | `dist/` | `/assets/*` |
| `index.html` at the root and no `package.json` | none | the files as they are (except `.git*` and `hostherd.yaml`) | nothing |

- **Install** follows the lockfile: `npm ci` (`package-lock.json`), `pnpm install --frozen-lockfile` (`pnpm-lock.yaml`) or `yarn install --frozen-lockfile` (`yarn.lock`); pnpm and yarn come through corepack. With two lockfiles, the `packageManager` field in package.json decides. With none, `npm install`.
- **Node.js** is `build.node` from `hostherd.yaml`, else the version in `.nvmrc` or `.node-version`, else 24.
- **The 404 page** is `/404.html` when the built site has one at its top.
- **Cached for a year** are the folders where these frameworks put files named after their content. If `hostherd.yaml` sets `build.output`, nothing is detected, so set `serve.immutable` yourself.
- Anything else, or two frameworks at once, stops the run with a message that says what to write in `hostherd.yaml`.

Sites that need a server running all the time (Next.js without `output: 'export'`, SvelteKit without the static adapter, Astro with a server adapter) aren't supported yet: the run says so and stops. The same goes for `services` (Postgres, MariaDB, Valkey) in `hostherd.yaml`: they come with sites that have a server.

## hostherd.yaml

Optional. Put it at the repository's root, and write only what detection gets wrong:

```yaml
# yaml-language-server: $schema=https://hostherd.com/schema/hostherd-v1.json
version: 1

build:
  command: npm ci && npm run build
  output: dist
  node: 22

serve:
  single_page_app: true
  not_found: /404.html
  immutable: [/assets/*]

environments:
  production:
    env:
      VITE_API_URL: https://api.example.com
  staging:
    env:
      VITE_API_URL: https://staging-api.example.com
```

The first line lets editors check the file as you type. The schema is [`schema/hostherd-v1.json`](schema/hostherd-v1.json).

| Setting | What it means |
| --- | --- |
| `version` | Always `1`. Required. |
| `build.command` | How to build the site from a fresh checkout, run from the repository's root. |
| `build.output` | The folder the build writes, e.g. `dist`. A single `.` publishes the repository's files as they are, without a build (then leave out `command`). |
| `build.node` | The Node.js major version, `20` to `26`. |
| `serve.not_found` | A page shown, with status 404, for addresses that don't exist, e.g. `/404.html`. Default: `/404.html` if the built site has one. |
| `serve.single_page_app` | `true` for apps that route in the browser (React Router, Vue Router): any address without a file shows `/index.html`. Addresses whose last part has a dot (`/logo.png`) still get a 404. Default `false`. |
| `serve.immutable` | Paths whose file names change when their content does. Browsers keep them for a year. Never `/*`. Default: the detected framework's folder (table above); `[]` turns it off. |
| `environments.<name>.env` | Values the build reads in that environment, e.g. `VITE_API_URL`. `<name>` is the environment's name in HostHerd's portal. **They end up public in your site's files**: names with `SECRET`, `PASSWORD` or `PRIVATE` are refused. Public browser keys (`VITE_MAPBOX_TOKEN`) are fine. |

Sites, branches and domains are not in this file: they are set in HostHerd's portal, so nobody who can push a branch can change where it publishes.

More examples: [Vite](examples/vite.yaml), [Astro](examples/astro.yaml), [Next.js export](examples/nextjs-export.yaml), [plain HTML](examples/plain-html.yaml).

## The checks

Before anything is uploaded, the built folder must:

- have an `index.html`, and the `serve.not_found` page if one is set;
- hold no `.env` or `.env.*` files, `.git`, `.npmrc`, SSH keys (`id_rsa`, `id_ed25519`...) or PEM private keys;
- have no symbolic links pointing outside it;
- hold at most 100,000 files and 2 GiB, and pack to at most 1 GiB.

## When a run fails

Each message names the problem and what to do. In full:

| The run says | What to do |
| --- | --- |
| `hostherd.yaml is not valid YAML` | Fix the line it names. |
| `Rename hostherd.yml to hostherd.yaml` | Only that exact name is read. |
| `version: must be 1`, `unknown key`, or another line about a setting | Fix that setting; the message says what it expects. |
| `remove 'account'` (or `site`, `branch`, `domains`) | These are set in HostHerd's portal now. Delete them from the file. |
| `looks like a secret` | Values in `env` are public. Keep secrets out of a static site. |
| `can't tell how to build this site` | Add `hostherd.yaml` with `build.command` and `build.output`, as the message shows. |
| `uses Vite but has no index.html at its root` | It's another framework (Remix, Nuxt, VitePress...): set `build.output`. |
| `package.json has no "build" script` | Add one, or set `build.command`. |
| `lockfiles of npm and yarn` (or others) | Delete the lockfiles you don't use, or set `packageManager` in package.json, or `build.command`. |
| `needs a server running all the time` | Not supported yet. The message says how to make it static, if it can be. |
| `The workflow gives no site id` or `... which is not a site id` | Under `uses: hostherd/deploy@...`, add `with:` and `site: site_...`, from the site's page in HostHerd's portal. Pull requests check this too. |
| `HostHerd is busy (503); asking again in ... s` | Not an error: the run keeps asking, backing off, for up to 4 minutes. |
| `GitHub gave this job no sign-in token` | Add `id-token: write` under `permissions:` in the workflow. |
| `Couldn't reach HostHerd`, `Couldn't get a sign-in token from GitHub`, `HostHerd sent an answer that isn't JSON` or `HostHerd answered 500` | Run the workflow again. If it keeps failing, write to support@hostherd.com with the run's link. |
| `HOSTHERD_TEST_PORTAL is for HostHerd's own tests` | Remove that variable from the workflow. |
| `The build failed` | The lines above it say why. Run the same command on your computer from a fresh clone. |
| `Couldn't copy the repository's files` | The lines above it say why. `actions/checkout` must run before this action. |
| `The build wrote no folder` | `build.output` doesn't match where the build puts the site. |
| `has no index.html` | The output folder is wrong, or the build failed quietly. |
| `serve.not_found is ..., but the build wrote no ...` | Fix the page's path, or remove `not_found`. |
| `must not be published` | A secret or Git file ended up in the built site. Remove it from `public/` or the build. |
| `links outside the site` | Replace the symbolic link with the file itself. |
| `The site has ... files`, `The site is ... MiB`, `The packed site is ... MiB` | Over the limits below. |
| `The upload to HostHerd's storage failed` | Run the workflow again. |
| `HostHerd's server couldn't put r... live: <reason>` | Fix what the reason says, then push again. |
| `is uploaded, but HostHerd's server didn't put it live` | Run the workflow again; if it happens again, write to support@hostherd.com with the run's link. |

When HostHerd refuses a request, the run shows HostHerd's own message (written for you), then one line of advice chosen by the reason HostHerd gives:

| Reason | The advice |
| --- | --- |
| `missing_site` | Add `with: site: site_...` under `uses: hostherd/deploy@...` in the workflow. |
| `wrong_commit` | Run the workflow again; if it repeats, write to support@hostherd.com with the run's link. |
| `repository_mismatch` | Check the `site:` id in the workflow: that site belongs to another repository. |
| `server_cancelled` | Nothing can be published to that server; write to support@hostherd.com if that's a surprise. |
| `event_not_allowed` | Only pushes and manual runs (workflow_dispatch) publish. |
| `branch_not_connected` | Connect this branch to an environment in HostHerd's portal to publish it. |
| `unknown_site` | Check the `site:` id in the workflow against the site's page in HostHerd's portal. |
| `unknown_release`, `release_exists`, `not_uploaded` | Run the workflow again. |
| `newer_release` | Nothing changed: a later run of this branch published first, so this older one stops (red). Nothing to do. |
| `too_many_uploads` | Let the other runs of this branch finish, then run this workflow again. |
| none, 401 | HostHerd didn't accept GitHub's proof of this repository and branch; its message says which check failed. |
| none, 413 | The site is over the limits below. |
| none, 429 | Run the workflow again in a few minutes. |
| none, 503 after 4 minutes | HostHerd stayed unavailable for 240 seconds: run the workflow again later. |
| any other | HostHerd's message alone. |

Notices, not errors:

- `This environment is held at r... since ...`: your release is uploaded and waits. Resume the environment in HostHerd's portal to put it live.
- `hostherd.yaml has build values for production, staging, but none for preview`: the environment names in `hostherd.yaml` don't match the portal's.

## Limits

- 100,000 files and 2 GiB unpacked, 1 GiB packed, per release.
- Builds run on GitHub, in your account's Actions minutes.
- Static sites only, for now.

## Developing this action

The action is `action.yml` plus small Python scripts in `scripts/`, which use only Python's standard library (GitHub's `ubuntu-24.04` runner has Python 3.12 and yq). The only other action it uses is `actions/setup-node`, pinned by commit.

Run the tests:

```sh
uv run --python 3.12 --with pytest --with jsonschema --with pyyaml pytest
```

The end-to-end tests run `action.yml`'s steps locally (`tests/run_action.py`) against a fake portal, OIDC service and storage (`tests/fake_portal.py`), on the sample sites in `tests/sites/`. No network, no Docker.

**For testing only:** `HOSTHERD_TEST_PORTAL` points the action at a fake portal, and must start with `http://127.0.0.1:`; any other value stops the run. With it, `HOSTHERD_TEST_WAIT_SECONDS` shortens the waits (for a release to go live, and for a busy portal). Never set either in a real workflow.

The signed upload address is masked (`::add-mask::`) before anything else is printed, so it never shows in the run's log.

## License

[MIT](LICENSE)
