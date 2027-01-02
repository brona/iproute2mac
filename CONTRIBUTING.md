# Contributing Guidelines

Brief guidelines to provide a quickstart when contributing to iproute2mac. Generally contributions are welcome. The maintainer generally tries to respond within a week.

This project is inspired by iproute2 on Linux. More information on the `ip` command can be found in the [man-page](https://man7.org/linux/man-pages/man8/ip.8.html) and [iproute2-page](http://www.policyrouting.org/iproute2.doc.html). As advertised in the README, provided functionality is limited and it will never fully match iproute2. This is due to fundamentally different networking stacks between Linux and macOS, which is BSD derived. For the more complex functionality the abstractions vary dramatically and there is no point in trying to create a translation layer. E.g. see [d645515](https://github.com/brona/iproute2mac/commit/d64551516147d9be06eef49afc5c45ef601b8e7f) for how we re-aligned the `ip route flush cache`.

The `ip` and `bridge` commands have source here:
* https://git.kernel.org/pub/scm/network/iproute2/iproute2.git/tree/ip/ip.c#n86
* https://git.kernel.org/pub/scm/network/iproute2/iproute2.git/tree/bridge/bridge.c#n52

## Objectives of the project

1. **Human troubleshooting (Primary):** Help users familiar with `iproute2` perform everyday network debugging on macOS (VPNs, multiple NICs, etc.).
2. **Scripting compatibility (Secondary):** Allow Linux `iproute2` scripts, build systems, and dev tools to run on macOS by matching exit codes, output formatting, and STDERR/STDOUT behaviour where practical. *(Not intended for embedding in production-grade systems, as full correctness and reliability cannot be guaranteed.)*
3. **Quality-of-life conveniences (Optional):** Provide macOS-specific enhancements that are meaningful to users, such as `ip link set en0 address random` and `ip link set en0 address factory`.

### Guidelines for contributors and agents

* **Predictable, fail-safe behaviour:** Exiting with `"not implemented"` (non-zero) is preferred over returning dummy/made-up data, silently dropping unsupported options, or implementing hacky workarounds when Linux and macOS stacks differ too much.
* **Match `iproute2` CLI semantics:** Aim to match `iproute2` exit codes (`2` on kernel refusal, `1` on unknown device, `255` on usage/not-implemented), JSON fields, and text formatting.
* **Side-effect visibility (explicit exception):** Unlike `iproute2`, commands that modify system state print what they run (`Executing: ...`, `Writing state ...`) by default, regardless of whether `stdout` is a TTY. Because AI agents and automation frequently invoke `iproute2mac` via non-TTY subprocesses—and modifying network state (especially via `sudo`) is risky—keeping these actions visible ensures callers and operators always see what is happening. Larger systems or scripts that assert specific or empty `stdout` should opt out with `IPROUTE2MAC_QUIET=1` (errors on failed commands are still printed to STDERR).
* **State files & `sudo` safety:** Ephemeral state that macOS does not track natively (`names.json`, `units.json`, `tc.json`) is stored under `/var/run/iproute2mac/` (overridable via `IPROUTE2MAC_RUNDIR` for testing) and written atomically as `root` (`0644`) via `save_state()`. Always validate values read from state files (e.g. against `ifconfig -l` or numeric formats) before passing them to `sudo` commands.
* **Security review & privileged execution:** Both runtime commands (for users) and [test/commands.sh](./test/commands.sh) (for developers and maintainers) routinely invoke `sudo`. Always review PR diffs carefully for unintended code execution or command injection—avoid `shell=True`, unvalidated argument/state interpolation, or risky shell expansions in scripts executed with elevated privileges. See [SECURITY.md](./SECURITY.md) for reporting vulnerabilities.

## Developer Setup
To test your code it can be useful to create an alias with the following command in your terminal:
```bash
alias ip="<path-to-repo>/iproute2mac/src/ip.py"
alias bridge="<path-to-repo>/iproute2mac/src/bridge.py"
```
To have it permanently add the above command to your `~/.zshrc` or `~/.bashrc` file.

## Testing

Unfortunately we do not have unit tests or any integration tests with reasonable coverage. This makes contributions quite risky. We effectively parse output of other binaries like `ifconfig` and thus the overall approach is quite fragile. Not even mentioning that there might be changes of behaviour between macOS versions.

1. Manual testing on your machine is the first step, we have [test/commands.sh](./test/commands.sh) script, which has couple standard use-cases and tests for exit codes. However you need to check correctness yourself.
    * This script should pass for every pull request and release.
    * If you add new commands please extend the test file.
2. [BrewTestBot](https://docs.brew.sh/BrewTestBot) runs the tests on multiple platforms (See example [here](https://github.com/Homebrew/homebrew-core/pull/179084)) during update of our Homebrew formula.
    *  During every release, it runs commands defined [here](https://github.com/Homebrew/homebrew-core/blob/master/Formula/i/iproute2mac.rb#L25) and checks for non-error exit codes.

**Any contributions refactoring the code and adding more comprehensive tests would be very welcome**. Generally we should aim to capture several sample real outputs of `ifconfig` and `netstat` on macOS and store the expected Linux-like output. Then we would feed the sample output into iproute2mac to mock the real CLI execution and compare the outputs. For commands that modify the stack, we should store the expected CLI command that is begin executed.

## Homebrew formula

https://github.com/Homebrew/homebrew-core/blob/master/Formula/i/iproute2mac.rb

## Release

1) [Create a new release](https://github.com/brona/iproute2mac/releases/new) on Github with assigning a new version tag, e.g. `v1.5.0`.
2) Download and re-upload the source and add it as an asset to the release, e.g. `
iproute2mac-1.5.0.tar.gz`. This allows for download statistics to be captured on Github.
3) **STOP HERE** under normal circumstances, Homebrew's [Autobump](https://docs.brew.sh/Autobump) will release new version on its own.
4) Calculate sha256 of the release, e.g. `sha256sum iproute2mac-1.5.0.tar.gz`
5) [Request Github access token](https://github.com/settings/tokens), requesting `public_repo` and `workflow` scopes.
6) [Bump the Homebrew formula](https://docs.brew.sh/How-To-Open-a-Homebrew-Pull-Request#submit-a-new-version-of-an-existing-formula), e.g. Run `HOMEBREW_GITHUB_API_TOKEN=<token> brew bump-formula-pr --url="https://github.com/brona/iproute2mac/releases/download/v1.5.0/iproute2mac-1.5.0.tar.gz" --sha256 "f842776ada1a51bb4a5c34e1e68471c85d7bf9f43511bdfef008074f82876a49" iproute2mac`

If you are doing bigger changes to the Homebrew formula, you need to fork and branch [homebrew-core](https://github.com/Homebrew/homebrew-core) manually.

## Commit and Pull Request hygiene

1) Small pull requests with a single feature are preferred.

2) Your Pull Request should include necessary changes to [test/commands.sh](./test/commands.sh) and [./README.md](./README.md).

3) Please add reasonable commit messages.

4) Please maintain commit atomicity, iproute2mac should work at each commit. E.g. You can squash your last 3 commits using: `git reset --soft HEAD~3`; `git commit`; `git push -f`

5) As part of your first pull request, please add yourself to [AUTHORS](./AUTHORS).
