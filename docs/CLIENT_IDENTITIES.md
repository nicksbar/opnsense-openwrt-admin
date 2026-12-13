# Client search and identity sources

## Search

The Clients page supports case-insensitive literal text filtering of hostname,
MAC, IP, DHCP description, identity source and every AP/network/radio association.
Filtering is local to the current client snapshot and remains active on refresh.
It does not create associations or change DHCP/AP state; failed refreshes retain
the prior snapshot with a stale-data notice. Raw JavaScript fixtures do not
replace authenticated browser acceptance.

### DHCP identity sources

Client hints are read only from configured IPv4 sources: enabled Kea, enabled
legacy ISC interfaces, or enabled dnsmasq with an IPv4 DHCP range. Disabled
sources are not queried, so old lease files do not silently override the active
backend. Kea/dnsmasq use fixed native configd lease actions; ISC reads its fixed
lease file and honors expiry and the final record for each address.

Legacy static maps, enabled Kea reservations and enabled dnsmasq MAC-bound host
entries can supply configured hints. Static hints do not prove a current lease
or wireless association. Dynamic hints join by normalized MAC only; conflicting
enabled sources are not arbitrarily selected. Names/descriptions are sanitized
and length-bounded. Unsupported IPv6 identity and neighbor joins are not guessed.

The API reports each source's lookup status and per-field provenance. The
displayed **checked** time is the lookup time, not an AP observation, a DHCP
daemon heartbeat or a lease-renewal timestamp. Source failures/invalid records
show an incomplete-identity notice while existing wireless associations remain
visible. This is fixture-tested support, not native hardware certification.
