# Development

This fork builds on [Udo/opnsense-openwrt-admin](https://github.com/Udo/opnsense-openwrt-admin)
at baseline `61a45352c0462418e5e339ccdffe9c367468a4ed`. Preserve upstream
copyright, attribution and the BSD license.

## Offline checks

```sh
bash scripts/check.sh
python3 scripts/check_ui_scripts.py
```

Use synthetic fixtures, temporary databases and mocked SSH/services. Never start
the production broker or contact APs as part of CI. PHP fixtures run locally
when PHP is available; hosted checks require it.

## Contribution gates

- Make focused changes with regression tests and explicit errors.
- Separate Linux checks from native OPNsense and authenticated browser evidence.
- Review schema compatibility, backups and rollback before deployment.
- Never commit credentials, keys, config.xml, real logs, client identities,
  operational screenshots, private service URLs or deployment evidence.
- Use documentation addresses and synthetic labels in examples.
- Review the complete proposed public history, not just its final tree.

See [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md),
[DEPLOYMENT.md](DEPLOYMENT.md) and [COMPATIBILITY.md](COMPATIBILITY.md).
