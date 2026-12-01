# Probing deployment claims instead of trusting them

Two cheap probes that turn "the config says so" into "I observed it". Both have
caught paper-only claims: a sandbox that never existed, and a token rotation that
never tested the old credential.

## 1. Did the unit actually get a mount namespace?

```bash
pid=$(systemctl --user show -p MainPID --value <unit>)
echo "svc=$(readlink /proc/$pid/ns/mnt)"
echo "me =$(readlink /proc/self/ns/mnt)"
```

Same link id = the service shares your mount namespace, so `PrivateTmp`,
`ProtectSystem`, `ProtectHome`, `ReadWritePaths` had **no effect** — regardless of
what `systemctl show` prints, which reports configured values, not applied ones.

Functional probe:

```bash
systemd-run --user --wait --pipe -p ProtectHome=read-only -p PrivateTmp=yes \
  /bin/sh -c 'touch "$HOME/.ns-probe" && echo WRITE_OK || echo WRITE_DENIED'
```

`WRITE_OK` proves the protection is not in force. Delete the probe file.

Root-level units get the namespace from PID 1 and behave as documented. The loud
sibling is `ProtectKernelModules=yes`: spawn fails with `status=218/CAPABILITIES`
instead of silently doing nothing.

## 2. Does an auth probe really send the credential it claims to?

A masked credential in a command line is a literal unless you interpolate it:
`-H "Authorization: Bearer ***"` returns 401 forever, so "old token rejected"
passes vacuously. Keep the secret out of `ps` **and** out of the source with a
header file:

```bash
umask 077; hdr=$(mktemp)
printf 'Authorization: Bearer %s\n' "$OLD_TOKEN" > "$hdr"
code=$(curl -s -o /dev/null -w '%{http_code}' -H @"$hdr" "$BASE/api/me")
rm -f "$hdr"
[ "$code" = 401 ] || fail "old token still accepted: $code"
```

Needs curl 7.55+ (`curl --version`). If the test suite stubs `curl` by URL, the
header never reaches the stub and the vacuous probe survives the tests: make the
stub record and assert the header, then mutate the script back to the literal
`***` and confirm the test goes red.

## Cleanup after any probe

- probe files created outside the sandbox removed
- unit reinstalled from the stable checkout; `systemctl --user is-active <unit>`
  active, `/healthz` and `/readyz` both 200
- drill doc records what the probe returned, not what the config intended
