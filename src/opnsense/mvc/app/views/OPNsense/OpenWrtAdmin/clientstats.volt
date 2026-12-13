{{ partial("OPNsense/OpenWrtAdmin/_js_utils") }}

<style>
    .openwrt-admin-client-summary {
        margin-bottom: 12px;
        color: #6b7280;
    }

    .openwrt-admin-client-association {
        margin-bottom: 6px;
    }

    .openwrt-admin-client-association:last-child {
        margin-bottom: 0;
    }

    .openwrt-admin-client-association-meta {
        color: #6b7280;
        font-size: 12px;
    }
</style>

<script>
    $(document).ready(function() {
        var tbody = $("#openwrtAdminClientStatsRows");
        var statusLine = $("#openwrtAdminClientStatsStatus");
        var summaryLine = $("#openwrtAdminClientStatsSummary");
        var brokerBanner = "#openwrtAdminClientStatsBrokerBanner";
        var searchInput = $("#openwrtAdminClientStatsSearch");
        var currentClients = [];
        var identityStatus = $("#openwrtAdminClientStatsIdentityStatus");
        searchInput.prop("disabled", true);

        function matchesSearch(client, query) {
            var fields = [client.mac, client.hostname, client.ip_address,
                client.description_guess, client.identity_source];
            (Array.isArray(client.associations) ? client.associations : []).forEach(function(association) {
                fields.push(association.ap_hostname, association.ap_address,
                    association.network_name, association.radio_name);
            });
            return fields.some(function(value) {
                return value !== null && value !== undefined &&
                    String(value).toLowerCase().indexOf(query) !== -1;
            });
        }

        function formatSignal(signal) {
            if (signal === null || signal === undefined || signal === "") {
                return "{{ lang._('signal n/a') }}";
            }
            return signal + " dBm";
        }

        function formatBytes(value) {
            if (value === null || value === undefined || value === "") {
                return "---";
            }

            var units = ["B", "KB", "MB", "GB", "TB"];
            var amount = Number(value);
            var unit = 0;
            while (amount >= 1024 && unit < units.length - 1) {
                amount /= 1024;
                unit += 1;
            }
            var decimals = amount >= 100 || unit === 0 ? 0 : 1;
            return amount.toFixed(decimals) + " " + units[unit];
        }

        function renderAssociations(client) {
            var wrapper = $("<div>");
            var associations = Array.isArray(client.associations) ? client.associations : [];

            if (!associations.length) {
                return $("<span>", {
                    class: "text-muted",
                    text: "n/a"
                });
            }

            associations.forEach(function(association) {
                var apLabel = association.ap_hostname || association.ap_address || "{{ lang._('Unknown AP') }}";
                var networkLabel = association.network_name || association.radio_name || "{{ lang._('unknown network') }}";
                wrapper.append(
                    $("<div>", {
                        class: "openwrt-admin-client-association"
                    }).append(
                        $("<div>").append(
                            $("<strong>").text(apLabel)
                        ).append(
                            $("<span>", {
                                text: " - " + formatSignal(association.signal_dbm)
                            })
                        )
                    ).append(
                        $("<div>", {
                            class: "openwrt-admin-client-association-meta",
                            text: networkLabel
                        })
                    ).append(
                        $("<div>", {
                            class: "openwrt-admin-client-association-meta",
                            text: "rx " + openwrtAdminFormatRate(association.rx_bps) + " / tx " + openwrtAdminFormatRate(association.tx_bps)
                        })
                    )
                );
            });

            return wrapper;
        }

        function renderRows(clients) {
            tbody.empty();
            summaryLine.text("");
            var query = String(searchInput.val() || "").trim().toLowerCase();
            var visibleClients = query ? clients.filter(function(client) {
                return matchesSearch(client, query);
            }) : clients;

            if (!clients.length) {
                summaryLine.text("{{ lang._('No clients are currently associated with any managed AP.') }}");
                tbody.append(
                    $("<tr>").append(
                        $("<td>", {
                            colspan: 6,
                            class: "text-center text-muted",
                            text: "{{ lang._('No Wi-Fi clients are currently connected.') }}"
                        })
                    )
                );
                return;
            }

            summaryLine.text(query
                ? visibleClients.length + " {{ lang._('of') }} " + clients.length + " {{ lang._('clients match the text filter.') }}"
                : clients.length + " {{ lang._('clients currently visible across the AP fleet.') }}");
            if (!visibleClients.length) {
                tbody.append($("<tr>").append($("<td>", {
                    colspan: 6,
                    class: "text-center text-muted",
                    text: "{{ lang._('No clients match the text filter.') }}"
                })));
                return;
            }

            visibleClients.forEach(function(client) {
                var hostname = client.hostname || "---";
                var ipAddress = client.ip_address || "---";
                var description = client.description_guess || "---";
                var primaryAssociation = Array.isArray(client.associations) && client.associations.length ? client.associations[0] : null;
                var throughput = primaryAssociation
                    ? "rx " + openwrtAdminFormatRate(primaryAssociation.rx_bps) + " / tx " + openwrtAdminFormatRate(primaryAssociation.tx_bps)
                    : "---";
                var totals = primaryAssociation
                    ? "rx " + formatBytes(primaryAssociation.rx_bytes) + " / tx " + formatBytes(primaryAssociation.tx_bytes)
                    : "---";

                tbody.append(
                    $("<tr>")
                        .append($("<td>").text(client.mac || ""))
                        .append($("<td>").append($("<div>").text(hostname)).append(
                            $("<div>", {class: "small text-muted"}).text(
                                "Lease/identity source: " + (client.identity_source || "unknown") +
                                (client.lease_expires_at ? " · lease expires " +
                                    new Date(client.lease_expires_at * 1000).toLocaleString() : "") +
                                " · IP source: " + (client.ip_address_source || "unknown") +
                                (client.identity_checked_at ? " · checked " +
                                    new Date(client.identity_checked_at * 1000).toLocaleTimeString() : "")
                            )
                        ))
                        .append($("<td>").text(ipAddress))
                        .append($("<td>").text(description))
                        .append($("<td>").append(
                            $("<div>").text(throughput),
                            $("<div>", {class: "small text-muted", text: totals})
                        ))
                        .append($("<td>").append(renderAssociations(client)))
                );
            });
        }

        function refreshClientStats() {
            openwrtAdminUpdateBrokerBanner(brokerBanner);
            ajaxCall("/api/openwrtadmin/service/clients/", {}, function(data) {
                if (!data || data.status !== "ok" || !Array.isArray(data.clients)) {
                    statusLine.text("{{ lang._('Client refresh failed. Displayed data may be stale.') }}");
                    return;
                }
                currentClients = data.clients;
                var sourceIssues = (Array.isArray(data.identity_sources) ? data.identity_sources : []).filter(function(source) {
                    return source.status === "error" || source.status === "partial";
                });
                identityStatus.text(sourceIssues.length
                    ? "{{ lang._('Identity hints incomplete; associations remain visible:') }} " +
                        sourceIssues.map(function(source) { return source.source + " (" + source.reason + ")"; }).join(", ")
                    : "");
                searchInput.prop("disabled", false);
                renderRows(currentClients);
                statusLine.text("{{ lang._('Updated') }} " + new Date().toLocaleTimeString());
            });
        }

        searchInput.on("input", function() {
            renderRows(currentClients);
        });
        refreshClientStats();
        window.setInterval(refreshClientStats, 10000);
    });
</script>

<div class="content-box">
    <div class="row">
        <div class="col-xs-12">
            <div class="alert alert-danger hidden" id="openwrtAdminClientStatsBrokerBanner"></div>
            <div class="box box-default">
                <div class="box-header with-border">
                    <h3 class="box-title">{{ lang._('Clients') }}</h3>
                    <div class="box-tools pull-right">
                        <span class="text-muted" id="openwrtAdminClientStatsStatus"></span>
                    </div>
                </div>
                <div class="box-body">
                    <div class="form-group">
                        <label for="openwrtAdminClientStatsSearch">{{ lang._('Filter clients') }}</label>
                        <input type="search" id="openwrtAdminClientStatsSearch" class="form-control"
                            aria-describedby="openwrtAdminClientStatsSearchHelp"
                            placeholder="{{ lang._('Hostname, MAC, IP, description, AP or network') }}">
                        <span class="help-block" id="openwrtAdminClientStatsSearchHelp">{{ lang._('Case-insensitive literal text search. The filter stays active during refresh.') }}</span>
                    </div>
                    <div class="openwrt-admin-client-summary" id="openwrtAdminClientStatsSummary"></div>
                    <p class="text-warning" id="openwrtAdminClientStatsIdentityStatus" role="status" aria-live="polite"></p>
                    <div class="table-responsive">
                    <table class="table table-striped table-hover">
                        <thead>
                            <tr>
                                <th>{{ lang._('Client MAC') }}</th>
                                <th>{{ lang._('Hostname') }}</th>
                                <th>{{ lang._('IP Address') }}</th>
                                <th>{{ lang._('DHCP Description') }}</th>
                                <th>{{ lang._('Bandwidth') }}</th>
                                <th>{{ lang._('APs / Signal') }}</th>
                            </tr>
                        </thead>
                        <tbody id="openwrtAdminClientStatsRows">
                            <tr>
                                <td colspan="6" class="text-center text-muted">{{ lang._('Loading client data...') }}</td>
                            </tr>
                        </tbody>
                    </table>
                    </div>
                </div>
            </div>
        </div>
    </div>
</div>
