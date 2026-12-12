{{ partial("OPNsense/OpenWrtAdmin/_js_utils") }}

<script>
    $(document).ready(function() {
        var keyRequestId = 0;
        var keyVisible = false;
        var keyHideTimer;
        function hidePrivateKey() {
            keyRequestId++; // Ignore responses arriving after hide/navigation.
            keyVisible = false;
            window.clearTimeout(keyHideTimer);
            $("#managedPrivateKeyValue").text("").prop("hidden", true);
            $("#managedPrivateKeyStatus").text("");
            $("#revealManagedPrivateKeyAct").attr("aria-expanded", "false")
                .text("{{ lang._('Reveal private key') }}");
        }
        $("#revealManagedPrivateKeyAct").on("click", function() {
            if (keyVisible) { hidePrivateKey(); return; }
            keyVisible = true;
            var requestId = ++keyRequestId;
            $(this).text("{{ lang._('Hide private key') }}");
            $("#managedPrivateKeyStatus").text("{{ lang._('Loading sensitive credential...') }}");
            $.ajax({url: '/api/openwrtadmin/general/reveal_managed_private_key',
                    type: 'POST', dataType: 'json', cache: false, timeout: 15000})
                .done(function(data) {
                    if (requestId !== keyRequestId) return;
                    if (!data || data.result !== 'ok' || typeof data.private_key !== 'string') {
                        hidePrivateKey();
                        $("#managedPrivateKeyStatus").text("{{ lang._('Private key unavailable.') }}");
                        return;
                    }
                    $("#managedPrivateKeyValue").text(data.private_key).prop("hidden", false);
                    $("#revealManagedPrivateKeyAct").attr("aria-expanded", "true");
                    $("#managedPrivateKeyStatus").text("{{ lang._('Sensitive credential. Automatically hidden after 60 seconds.') }}");
                    keyHideTimer = window.setTimeout(hidePrivateKey, 60000);
                })
                .fail(function() {
                    if (requestId !== keyRequestId) return;
                    hidePrivateKey();
                    $("#managedPrivateKeyStatus").text("{{ lang._('Private key reveal failed.') }}");
                });
        });
        $(document).on("visibilitychange", function() { if (document.hidden) hidePrivateKey(); });
        $(window).on("pagehide blur", hidePrivateKey);
        $(document).on("keydown", function(event) { if (event.key === "Escape") hidePrivateKey(); });

        function refreshSettings() {
            return mapDataToFormUI({'frmGeneralSettings': '/api/openwrtadmin/general/get'}).done(function() {
                $("#settings\\.managed_public_key").attr("readonly", "readonly");
            });
        }

        refreshSettings();

        $("#saveSettingsAct").click(function() {
            saveFormToEndpoint('/api/openwrtadmin/general/set', 'frmGeneralSettings');
        });

        $("#generateManagedKeyAct").click(function() {
            hidePrivateKey();
            saveFormToEndpoint('/api/openwrtadmin/general/set', 'frmGeneralSettings', function() {
                ajaxCall('/api/openwrtadmin/general/generate_managed_keypair/', {
                    settings: {
                        managed_key_comment: $("#settings\\.managed_key_comment").val()
                    }
                }, function(data) {
                    if (data.result === 'saved') {
                        refreshSettings();
                    }
                });
            }, true);
        });

        $("#copyManagedPublicKeyAct").click(function() {
            var publicKey = $("#settings\\.managed_public_key").val();
            if (!publicKey) {
                $("#managedKeyCopyStatus").text("{{ lang._('No managed public key available.') }}");
                return;
            }

            openwrtAdminCopyToClipboard(publicKey).then(function() {
                $("#managedKeyCopyStatus").text("{{ lang._('Copied.') }}");
            }).catch(function() {
                $("#managedKeyCopyStatus").text("{{ lang._('Clipboard access failed.') }}");
            });
        });
    });
</script>

<div class="content-box">
    {{ partial("layout_partials/base_form",['fields':generalForm,'id':'frmGeneralSettings'])}}
    <div class="col-md-12">
        <p class="text-muted">{{ lang._("The managed SSH private key stays on the firewall and is hidden unless explicitly revealed. Configuration backups contain credentials; keep them restricted. Generating a replacement key requires updating authorized keys on the APs.") }}</p>
        <hr />
        <button class="btn btn-primary" id="saveSettingsAct" type="button"><b>{{ lang._('Save') }}</b></button>
        <button class="btn btn-default" id="generateManagedKeyAct" type="button"><b>{{ lang._('Generate SSH Keypair') }}</b></button>
        <button class="btn btn-default" id="copyManagedPublicKeyAct" type="button"><b>{{ lang._('Copy Public Key') }}</b></button>
        <button class="btn btn-default" id="revealManagedPrivateKeyAct" type="button" aria-controls="managedPrivateKeyValue" aria-expanded="false">{{ lang._('Reveal private key') }}</button>
        <span id="managedPrivateKeyStatus" role="status" aria-live="polite"></span>
        <pre id="managedPrivateKeyValue" hidden></pre>
        <span id="managedKeyCopyStatus" class="text-muted"></span>
    </div>
</div>

{{ partial("OPNsense/OpenWrtAdmin/_logging_plan", ['logging_mode': 'settings']) }}
