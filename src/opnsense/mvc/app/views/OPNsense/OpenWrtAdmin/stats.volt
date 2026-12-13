<script src="/ui/js/moment-with-locales.min.js"></script>
<script src="/ui/js/chart.umd.min.js"></script>
<script src="/ui/js/chartjs-adapter-moment.min.js"></script>
{{ partial("OPNsense/OpenWrtAdmin/_js_utils") }}

<style>
    .openwrt-admin-stats-toolbar {
        margin-bottom: 18px;
    }

    .openwrt-admin-stats-toolbar .help-block {
        margin-bottom: 0;
    }

    .openwrt-admin-stats-toolbar .form-group {
        margin-bottom: 12px;
    }

    .openwrt-admin-stats-presets {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 6px;
    }

    .openwrt-admin-stats-chart-wrap {
        position: relative;
        min-height: 320px;
    }

    .openwrt-admin-stats-empty {
        padding: 18px 0 4px;
    }

    .openwrt-admin-stats-chart-note {
        color: inherit;
        opacity: 0.8;
        font-size: 12px;
        margin-top: 8px;
    }

    .openwrt-admin-stats-actions {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
    }

    .openwrt-admin-stats-filter-select + .bootstrap-select {
        width: 100% !important;
    }
</style>

<script>
    $(document).ready(function() {
        var brokerBanner = "#openwrtAdminStatsBrokerBanner";
        var statusLine = $("#openwrtAdminStatsStatus");
        var emptyState = $("#openwrtAdminStatsEmpty");
        var clientsChart;
        var resourceCharts = {};
        var lastStatsData;
        var signalChart;
        var statsRequest;
        var statsSequence = 0;

        function formatLocalInputValue(date) {
            function pad(value) {
                return String(value).padStart(2, "0");
            }

            return date.getFullYear() + "-" +
                pad(date.getMonth() + 1) + "-" +
                pad(date.getDate()) + "T" +
                pad(date.getHours()) + ":" +
                pad(date.getMinutes());
        }

        function parseLocalInputToIso(value) {
            if (!value) {
                return "";
            }

            var date = new Date(value);
            if (isNaN(date.getTime())) {
                return "";
            }
            return date.toISOString();
        }

        function currentFilters() {
            return {
                start_at: parseLocalInputToIso($("#openwrtAdminStatsStartAt").val()),
                end_at: parseLocalInputToIso($("#openwrtAdminStatsEndAt").val()),
                routers: $("#openwrtAdminStatsRouters").val() || [],
                networks: $("#openwrtAdminStatsNetworks").val() || []
            };
        }

        function formatDateTime(value) {
            if (!value) {
                return "---";
            }
            var date = new Date(value);
            if (isNaN(date.getTime())) {
                return value;
            }
            return date.toLocaleString();
        }

        function colorForIndex(index, alpha) {
            var hue = (index * 67) % 360;
            var opacity = alpha === undefined ? 1 : alpha;
            return "hsla(" + hue + ", 68%, 44%, " + opacity + ")";
        }

        function applyOptions(select, items, selectedValues, valueKey, labelBuilder) {
            var currentSelection = Array.isArray(selectedValues) ? selectedValues.slice() : [];
            var previousSelection = $(select).val() || [];
            if (!currentSelection.length) {
                currentSelection = previousSelection;
            }

            $(select).empty();
            items.forEach(function(item) {
                var value = String(item[valueKey] || "");
                if (!value) {
                    return;
                }

                $("<option>", {
                    value: value,
                    text: labelBuilder(item),
                    selected: currentSelection.indexOf(value) !== -1
                }).appendTo(select);
            });

            $(select).selectpicker("refresh");
        }

        function buildClientDatasets(rows) {
            var grouped = {};
            rows.forEach(function(row) {
                var network = row.network_name || "{{ lang._('Unknown network') }}";
                if (!grouped[network]) {
                    grouped[network] = [];
                }
                grouped[network].push({
                    x: row.hour_bucket,
                    y: row.avg_clients
                });
            });

            return Object.keys(grouped).sort().map(function(network, index) {
                return {
                    label: network,
                    data: grouped[network],
                    borderColor: colorForIndex(index, 0.95),
                    backgroundColor: colorForIndex(index, 0.18),
                    borderWidth: 2,
                    pointRadius: 1.5,
                    pointHoverRadius: 4,
                    tension: 0.2,
                    fill: false
                };
            });
        }

        function buildSignalDatasets(rows) {
            var grouped = {};
            rows.forEach(function(row) {
                var network = row.network_name || "{{ lang._('Unknown network') }}";
                if (!grouped[network]) {
                    grouped[network] = {
                        avg: [],
                        best: [],
                        worst: []
                    };
                }

                grouped[network].avg.push({x: row.hour_bucket, y: row.avg_signal_dbm});
                grouped[network].best.push({x: row.hour_bucket, y: row.best_signal_dbm});
                grouped[network].worst.push({x: row.hour_bucket, y: row.worst_signal_dbm});
            });

            var datasets = [];
            Object.keys(grouped).sort().forEach(function(network, index) {
                var base = colorForIndex(index, 1);
                datasets.push({
                    label: network + " avg",
                    data: grouped[network].avg,
                    borderColor: base,
                    backgroundColor: colorForIndex(index, 0.16),
                    borderWidth: 2.4,
                    pointRadius: 1.2,
                    pointHoverRadius: 4,
                    tension: 0.2,
                    spanGaps: false,
                    fill: false
                });
                datasets.push({
                    label: network + " best",
                    data: grouped[network].best,
                    borderColor: colorForIndex(index, 0.55),
                    borderDash: [7, 4],
                    borderWidth: 1.8,
                    pointRadius: 0,
                    pointHoverRadius: 3,
                    tension: 0.2,
                    spanGaps: false,
                    fill: false
                });
                datasets.push({
                    label: network + " worst",
                    data: grouped[network].worst,
                    borderColor: colorForIndex(index, 0.38),
                    borderDash: [2, 4],
                    borderWidth: 1.8,
                    pointRadius: 0,
                    pointHoverRadius: 3,
                    tension: 0.2,
                    spanGaps: false,
                    fill: false
                });
            });

            return datasets;
        }

        // Resource helpers: pure data transforms, exercised with synthetic fixtures.
        function resourceDatasets(rows, routers, metric) {
            var labels = {}, grouped = {}, datasets = [];
            routers.forEach(function(r) { labels[r.router_uuid] = r.label || r.router_uuid; });
            rows.forEach(function(row) {
                (grouped[row.router_uuid] || (grouped[row.router_uuid] = [])).push(row);
            });
            Object.keys(grouped).sort().forEach(function(id, index) {
                var records = grouped[id].slice().sort(function(a, b) { return a.hour_bucket.localeCompare(b.hour_bucket); });
                var low = metric.indexOf('available') === 0, divisor = metric.endsWith('_bytes') ? 1048576 : 1;
                var mean = [], extreme = [], previous = null, step = 3600000;
                records.forEach(function(row) {
                    var time = Date.parse(row.hour_bucket), value = row.metrics[metric];
                    if (previous !== null && time - previous > step) {
                        // Explicit null stops Chart.js joining an unobserved hour.
                        mean.push({x: new Date(previous + step).toISOString(), y: null});
                        extreme.push({x: new Date(previous + step).toISOString(), y: null});
                    }
                    mean.push({x: row.hour_bucket, y: value ? value.mean / divisor : null});
                    extreme.push({x: row.hour_bucket, y: value ? value[low ? 'min' : 'max'] / divisor : null});
                    previous = time; step = (row.resolution_seconds || 3600) * 1000;
                });
                [[mean, ' mean', []], [extreme, low ? ' minimum' : ' maximum', [5, 3]]].forEach(function(spec) {
                    datasets.push({label: (labels[id] || id) + spec[1], data: spec[0], borderDash: spec[2],
                        borderColor: colorForIndex(index, 0.9), borderWidth: 2, pointRadius: 2,
                        pointHoverRadius: 4, fill: false, spanGaps: false, tension: 0});
                });
            });
            return datasets;
        }

        function resourceSummary(rows) {
            var grouped = {};
            rows.forEach(function(row) {
                var s = grouped[row.router_uuid] || (grouped[row.router_uuid] = {
                    samples: 0, reachable: 0, known: 0, warning: 0, critical: 0,
                    resets: 0, minimum: null, minimumBytes: null, peakLoad: null, peakDisk: null, sum: 0, latest: ''});
                s.samples += row.samples; s.reachable += row.reachable_samples;
                s.warning += row.warning_samples; s.critical += row.critical_samples;
                s.resets += row.uptime_resets;
                s.latest = s.latest > row.last_sample ? s.latest : row.last_sample;
                [['load_1m', 'peakLoad'], ['root_used_pct', 'peakDisk']].forEach(function(spec) {
                    var metric = row.metrics[spec[0]];
                    if (metric) { s[spec[1]] = s[spec[1]] === null ? metric.max : Math.max(s[spec[1]], metric.max); }
                });
                var percent = row.metrics.available_pct, bytes = row.metrics.available_bytes;
                if (percent) {
                    s.known += percent.count; s.sum += percent.mean * percent.count;
                    s.minimum = s.minimum === null ? percent.min : Math.min(s.minimum, percent.min);
                }
                if (bytes) { s.minimumBytes = s.minimumBytes === null ? bytes.min : Math.min(s.minimumBytes, bytes.min); }
            });
            return grouped;
        }
        // End pure resource helpers.

        function renderResources(data) {
            var resource = data.resources || {}, rows = resource.rows || [], routers = data.routers || [];
            var units = {available_pct: 'Available RAM (%)', available_bytes: 'Available RAM (MiB)',
                load_1m: 'Load (1 minute, not CPU %)', root_used_pct: 'Root filesystem used (%)',
                free_bytes: 'Free RAM (MiB)', cached_bytes: 'Cached RAM (MiB)',
                buffered_bytes: 'Buffered RAM (MiB)', slab_bytes: 'Slab RAM (MiB)', total_bytes: 'Total RAM (MiB)'};
            Object.keys(units).forEach(function(metric) {
                if (!resourceCharts[metric]) {
                    resourceCharts[metric] = new Chart(document.getElementById('resource_' + metric), {
                        type: 'line', data: {datasets: []}, options: {responsive: true, maintainAspectRatio: false,
                            animation: false, interaction: {mode: 'nearest', intersect: false},
                            plugins: {legend: {position: 'bottom'}},
                            scales: {x: {type: 'time', time: {tooltipFormat: 'YYYY-MM-DD HH:mm'}},
                                y: {beginAtZero: true, title: {display: true, text: units[metric]}}}}});
                }
                var chart = resourceCharts[metric];
                chart.data.datasets = resourceDatasets(rows, routers, metric);
                chart.options.scales.x.min = resource.start_at || data.start_at;
                chart.options.scales.x.max = resource.end_at || data.end_at;
                chart.options.scales.y.max = metric.endsWith('_pct') ? 100 : undefined;
                chart.update('none');
            });
            var summary = resourceSummary(rows), labels = {}, table = $('#openwrtAdminResourceSummary').empty();
            routers.forEach(function(r) { labels[r.router_uuid] = r.label || r.router_uuid; });
            function numeric(value, unit) { return value === null ? 'Unavailable' : value.toFixed(1) + unit; }
            Object.keys(summary).sort(function(a, b) {
                var av = summary[a].minimum, bv = summary[b].minimum;
                return (av === null ? Infinity : av) - (bv === null ? Infinity : bv) || a.localeCompare(b);
            }).forEach(function(id) {
                var s = summary[id], row = $('<tr>');
                [labels[id] || id, numeric(s.minimum, '%'), numeric(s.minimumBytes === null ? null : s.minimumBytes / 1048576, ' MiB'),
                    numeric(s.known ? s.sum / s.known : null, '%'), numeric(s.peakLoad, ''), numeric(s.peakDisk, '%'), s.warning + ' / ' + s.critical,
                    s.reachable + '/' + s.samples + ' reachable; ' + s.known + ' RAM samples', s.resets,
                    formatDateTime(s.latest)].forEach(function(value) { row.append($('<td>').text(value)); });
                table.append(row);
            });
            var notice = rows.length ? 'Resource observations; network filters do not apply. Missing intervals are gaps. Resolution is configured in Settings; existing history keeps its original resolution.' :
                'No retained resource samples in this range. History begins after upgrading; older data is not backfilled.';
            if (resource.range_clipped) { notice += ' Resource view limited to the last 31 days of the requested range.'; }
            if (resource.truncated) { notice += ' Point limit reached: only the newest resource points are shown.'; }
            $('#openwrtAdminResourceStatus').text(notice);
        }

        function ensureCharts() {
            if (!clientsChart) {
                clientsChart = new Chart(document.getElementById("openwrtAdminClientsChart"), {
                    type: "line",
                    data: {datasets: []},
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: false,
                        interaction: {
                            mode: "nearest",
                            intersect: false
                        },
                        plugins: {
                            legend: {
                                position: "bottom"
                            }
                        },
                        scales: {
                            x: {
                                type: "time",
                                bounds: "ticks",
                                time: {
                                    tooltipFormat: "YYYY-MM-DD HH:mm",
                                    round: "hour",
                                    displayFormats: {
                                        hour: "MMM D HH:mm",
                                        day: "MMM D"
                                    }
                                },
                                title: {
                                    display: true,
                                    text: "{{ lang._('Time') }}"
                                }
                            },
                            y: {
                                beginAtZero: true,
                                title: {
                                    display: true,
                                    text: "{{ lang._('Clients') }}"
                                }
                            }
                        }
                    }
                });
            }

            if (!signalChart) {
                signalChart = new Chart(document.getElementById("openwrtAdminSignalChart"), {
                    type: "line",
                    data: {datasets: []},
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: false,
                        interaction: {
                            mode: "nearest",
                            intersect: false
                        },
                        plugins: {
                            legend: {
                                position: "bottom"
                            }
                        },
                        scales: {
                            x: {
                                type: "time",
                                bounds: "ticks",
                                time: {
                                    tooltipFormat: "YYYY-MM-DD HH:mm",
                                    round: "hour",
                                    displayFormats: {
                                        hour: "MMM D HH:mm",
                                        day: "MMM D"
                                    }
                                },
                                title: {
                                    display: true,
                                    text: "{{ lang._('Time') }}"
                                }
                            },
                            y: {
                                reverse: false,
                                suggestedMin: -90,
                                suggestedMax: -35,
                                title: {
                                    display: true,
                                    text: "{{ lang._('Signal (dBm)') }}"
                                }
                            }
                        }
                    }
                });
            }
        }

        function applyPreset(days) {
            var end = new Date();
            var start = new Date(end.getTime() - (days * 24 * 60 * 60 * 1000));
            $("#openwrtAdminStatsEndAt").val(formatLocalInputValue(end));
            $("#openwrtAdminStatsStartAt").val(formatLocalInputValue(start));
        }

        function renderStats(data) {
            lastStatsData = data;
            renderResources(data);
            var rows = Array.isArray(data.rows) ? data.rows : [];
            var hours = {}, networks = {}, newest = "";
            rows.forEach(function(row) {
                hours[row.hour_bucket] = true;
                networks[row.network_name] = true;
                if (row.hour_bucket > newest) { newest = row.hour_bucket; }
            });
            $("#openwrtAdminStatsSummary").text(rows.length ?
                Object.keys(networks).length + " networks · " + Object.keys(hours).length +
                " hourly buckets · Latest " + formatDateTime(newest) : "No history for these filters");
            ensureCharts();

            clientsChart.data.datasets = buildClientDatasets(rows);
            clientsChart.options.scales.x.min = data.start_at || null;
            clientsChart.options.scales.x.max = data.end_at || null;
            clientsChart.update("none");

            signalChart.data.datasets = buildSignalDatasets(rows);
            signalChart.options.scales.x.min = data.start_at || null;
            signalChart.options.scales.x.max = data.end_at || null;
            signalChart.update("none");

            if (!rows.length) {
                emptyState.removeClass("hidden").text("{{ lang._('No hourly stats are available for the current filters yet.') }}");
            } else {
                emptyState.addClass("hidden").text("");
            }

            applyOptions(
                "#openwrtAdminStatsRouters",
                Array.isArray(data.routers) ? data.routers : [],
                data.selected_routers || [],
                "router_uuid",
                function(item) {
                    return item.label || item.address || item.router_uuid;
                }
            );
            applyOptions(
                "#openwrtAdminStatsNetworks",
                Array.isArray(data.networks) ? data.networks : [],
                data.selected_networks || [],
                "name",
                function(item) {
                    return item.name;
                }
            );

            statusLine.text("{{ lang._('Updated') }} " + new Date().toLocaleTimeString());
        }

        function loadStats() {
            var filters = currentFilters();
            if (!filters.start_at || !filters.end_at || filters.start_at >= filters.end_at) {
                statusLine.text("{{ lang._('Choose a valid start and end time.') }}");
                return;
            }
            var sequence = ++statsSequence;
            if (statsRequest) { statsRequest.abort(); }
            statusLine.text("{{ lang._('Loading…') }}");
            openwrtAdminUpdateBrokerBanner(brokerBanner);
            statsRequest = $.ajax({
                url: "/api/openwrtadmin/service/stats/",
                type: "POST", dataType: "json",
                data: filters, timeout: 30000
            }).done(function(data) {
                if (sequence !== statsSequence) { return; }
                if (!data || data.status !== "ok" || !Array.isArray(data.rows)) {
                    statusLine.text("{{ lang._('Refresh failed · displayed history may be stale') }}");
                    return;
                }
                renderStats(data);
            }).fail(function(xhr, reason) {
                if (sequence === statsSequence && reason !== "abort") {
                    statusLine.text("{{ lang._('Refresh failed · displayed history may be stale') }}");
                }
            });
        }

        $("#openwrtAdminStatsApply").click(function() {
            loadStats();
        });


        $("#openwrtAdminStatsReset").click(function() {
            $("#openwrtAdminStatsRouters").val([]);
            $("#openwrtAdminStatsNetworks").val([]);
            applyPreset(7);
            loadStats();
        });

        $(".openwrtAdminStatsPreset").click(function() {
            applyPreset(parseInt($(this).data("days"), 10) || 7);
            loadStats();
        });

        applyPreset(7);
        $(".openwrt-admin-stats-filter-select").selectpicker({
            selectedTextFormat: "count > 2",
            countSelectedText: function(selected, total) {
                return selected + " / " + total + " selected";
            },
            noneSelectedText: "{{ lang._('All') }}",
            liveSearch: true,
            actionsBox: true,
            width: "100%"
        });

        loadStats();
    });
</script>

<div class="content-box">
    <div class="row">
        <div class="col-xs-12">
            <div class="alert alert-danger hidden" id="openwrtAdminStatsBrokerBanner"></div>
            <div class="box box-default">
                <div class="box-header with-border">
                    <h3 class="box-title">{{ lang._('AP & Wi-Fi History') }}</h3>
                    <div class="box-tools pull-right">
                        <span class="text-muted" id="openwrtAdminStatsStatus"></span>
                    </div>
                </div>
                <div class="box-body">
                    <div class="row openwrt-admin-stats-toolbar">
                        <div class="col-sm-3">
                            <div class="form-group">
                            <label for="openwrtAdminStatsRouters">{{ lang._('AP Filter') }}</label>
                            <select class="selectpicker openwrt-admin-stats-filter-select" id="openwrtAdminStatsRouters" multiple data-actions-box="true" data-live-search="true" data-selected-text-format="count > 2" title="{{ lang._('All APs') }}"></select>
                            </div>
                        </div>
                        <div class="col-sm-3">
                            <div class="form-group">
                            <label for="openwrtAdminStatsNetworks">{{ lang._('Wi-Fi Networks') }}</label>
                            <select class="selectpicker openwrt-admin-stats-filter-select" id="openwrtAdminStatsNetworks" multiple data-actions-box="true" data-live-search="true" data-selected-text-format="count > 2" title="{{ lang._('All networks') }}"></select>
                            </div>
                        </div>
                        <div class="col-sm-2">
                            <div class="form-group">
                            <label for="openwrtAdminStatsStartAt">{{ lang._('Start') }}</label>
                            <input class="form-control" id="openwrtAdminStatsStartAt" type="datetime-local" />
                            </div>
                        </div>
                        <div class="col-sm-2">
                            <div class="form-group">
                            <label for="openwrtAdminStatsEndAt">{{ lang._('End') }}</label>
                            <input class="form-control" id="openwrtAdminStatsEndAt" type="datetime-local" />
                            </div>
                        </div>
                        <div class="col-sm-2">
                            <div class="form-group">
                            <label>{{ lang._('Actions') }}</label>
                            <div class="openwrt-admin-stats-actions">
                                <button class="btn btn-primary" id="openwrtAdminStatsApply" type="button">{{ lang._('Apply') }}</button>
                                <button class="btn btn-default" id="openwrtAdminStatsReset" type="button">{{ lang._('Reset') }}</button>
                            </div>
                            <div class="openwrt-admin-stats-presets">
                                <button class="btn btn-xs btn-default openwrtAdminStatsPreset" data-days="1" type="button">{{ lang._('24h') }}</button>
                                <button class="btn btn-xs btn-default openwrtAdminStatsPreset" data-days="7" type="button">{{ lang._('7d') }}</button>
                                <button class="btn btn-xs btn-default openwrtAdminStatsPreset" data-days="30" type="button">{{ lang._('30d') }}</button>
                                <button class="btn btn-xs btn-default openwrtAdminStatsPreset" data-days="90" type="button">{{ lang._('90d') }}</button>
                            </div>
                            </div>
                        </div>
                    </div>

                    <p id="openwrtAdminStatsSummary" role="status" aria-live="polite"></p>
                    <hr />

                    <div class="box box-default">
                        <div class="box-header"><h3 class="box-title">{{ lang._('AP resource summary and trends') }}</h3></div>
                        <div class="box-body">
                            <div class="table-responsive"><table class="table table-condensed">
                                <thead><tr><th>{{ lang._('AP') }}</th><th>{{ lang._('Lowest headroom') }}</th><th>{{ lang._('Lowest available RAM') }}</th><th>{{ lang._('Mean headroom') }}</th><th>{{ lang._('Peak load') }}</th><th>{{ lang._('Peak disk use') }}</th><th>{{ lang._('Warning / critical samples') }}</th><th>{{ lang._('Observed polls / RAM samples') }}</th><th>{{ lang._('Uptime resets') }}</th><th>{{ lang._('Last observation') }}</th></tr></thead>
                                <tbody id="openwrtAdminResourceSummary"></tbody>
                            </table></div>
                            <p class="help-block">{{ lang._('Warning counts include critical samples, using the thresholds active at collection. They are not continuous low-memory durations. Network filters affect Wi-Fi charts only. Uptime resets are observed decreases, not inferred reboot causes.') }}</p>
<p role="status" id="openwrtAdminResourceStatus"></p>
<p class="help-block">Solid: interval mean; dashed: observed minimum available RAM or maximum of other metrics. Memory categories overlap; do not add them. Load is not CPU utilization. Unsupported values stay blank.</p>
<h4>Available RAM (%)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_available_pct"></canvas></div>
<h4>Available RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_available_bytes"></canvas></div>
<h4>System load (1 minute)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_load_1m"></canvas></div>
<h4>Root filesystem used (%)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_root_used_pct"></canvas></div>
<h4>Free RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_free_bytes"></canvas></div>
<h4>Cached RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_cached_bytes"></canvas></div>
<h4>Buffered RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_buffered_bytes"></canvas></div>
<h4>Slab RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_slab_bytes"></canvas></div>
<h4>Total RAM (MiB)</h4><div class="openwrt-admin-stats-chart-wrap"><canvas id="resource_total_bytes"></canvas></div>
                        </div>
                    </div>

                    <div class="box box-default">
                        <div class="box-header with-border">
                            <h3 class="box-title">{{ lang._('Clients per Wi-Fi Network') }}</h3>
                        </div>
                        <div class="box-body">
                            <div class="openwrt-admin-stats-chart-wrap">
                                <canvas id="openwrtAdminClientsChart"></canvas>
                            </div>
                            <div class="openwrt-admin-stats-chart-note">{{ lang._('Hourly average per reporting AP, grouped by network—not a fleet client total.') }}</div>
                        </div>
                    </div>

                    <div class="box box-default">
                        <div class="box-header with-border">
                            <h3 class="box-title">{{ lang._('Signal Strength') }}</h3>
                        </div>
                        <div class="box-body">
                            <div class="openwrt-admin-stats-chart-wrap">
                                <canvas id="openwrtAdminSignalChart"></canvas>
                            </div>
                            <div class="openwrt-admin-stats-chart-note">{{ lang._('Average signal is shown as a solid line; best and worst observed client signal per hour are dashed.') }}</div>
                        </div>
                    </div>

                    <div class="text-center text-muted openwrt-admin-stats-empty hidden" id="openwrtAdminStatsEmpty"></div>
                </div>
            </div>
        </div>
    </div>
</div>
