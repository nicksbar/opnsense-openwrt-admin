#!/bin/sh
# Offline checks only: never contact APs or start the broker.
set -eu
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -p 'test_*.py'
sh -n scripts/install.sh
bash -n scripts/deploy-dev.sh
sh -n src/opnsense/scripts/OPNsense/OpenWrtAdmin/brokerctl.sh
find src/etc/rc.d src/etc/rc.syshook.d -type f -exec sh -c 'for file do sh -n "$file" || exit 1; done' sh {} +
git diff --check
python3 scripts/check_ui_scripts.py
node --test tests/test_ci_scope.mjs tests/test_resource_ui.mjs
if command -v php >/dev/null 2>&1; then
    find src tests -type f -name '*.php' -exec sh -c 'for file do php -l "$file" || exit 1; done' sh {} +
    php tests/test_service_methods.php src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/ServiceController.php
    php tests/test_runtime_config.php src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/RuntimeConfig.php
    php tests/test_configd_worker.php src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/ConfigdWorkerClient.php
    php tests/test_plugin_logger.php src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/Logger.php
    php tests/test_policy_actions.php src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/PolicyController.php
    php tests/test_general_security.php src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/GeneralController.php
    php tests/test_logging_actions.php src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/LoggingController.php
    php tests/test_logging_preview.php src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/LoggingController.php
    php tests/test_dhcp.php src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    cp src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/DhcpHelper.php "$tmp/"
    cp src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/ServiceController.php "$tmp/"
    php tests/test_clients.php "$tmp"
else
    echo "PHP checks skipped locally: matching OPNsense runtime required."
fi
