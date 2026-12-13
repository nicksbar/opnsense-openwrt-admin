#!/usr/bin/env python3
"""Publish built assets; retry safely, never overwrite a released asset."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request


class AssetRedirect(urllib.request.HTTPRedirectHandler):
    """Keep job credentials on their API origin, never on a CDN redirect."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != 'https':
            raise ValueError('Refusing insecure asset redirect')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            redirected.remove_header('Authorization')
        return redirected


def download_asset(asset, provider, api, token):
    url = asset.get('url', asset['browser_download_url']) if provider == 'github' else asset['browser_download_url']
    if urllib.parse.urlsplit(url).scheme != 'https':
        raise ValueError('Asset download must use HTTPS')
    if urllib.parse.urlsplit(url).netloc != urllib.parse.urlsplit(api).netloc:
        # Public external download links never receive the job token.
        with urllib.request.urlopen(url, timeout=120) as response:
            return response.read()
    request = urllib.request.Request(url, headers={
        'Authorization': ('Bearer ' if provider == 'github' else 'token ') + token,
        'Accept': 'application/octet-stream', 'User-Agent': 'openwrt-admin-release'})
    with urllib.request.build_opener(AssetRedirect()).open(request, timeout=120) as response:
        return response.read()


def publish(provider, api, repo, tag, directory, token):
    if not api.startswith('https://'):
        raise ValueError('Release API must use HTTPS')
    base = api.rstrip('/') + '/repos/' + repo + '/releases'

    def request(url, data=None, method=None, content_type='application/json', raw=False):
        req = urllib.request.Request(url, data=data, method=method, headers={
            'Authorization': ('Bearer ' if provider == 'github' else 'token ') + token,
            'Content-Type': content_type, 'User-Agent': 'openwrt-admin-release'})
        with urllib.request.urlopen(req, timeout=120) as response:
            return response.read() if raw else json.load(response)

    try:
        existing = request(base + '/tags/' + urllib.parse.quote(tag, safe=''))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        existing = request(base, json.dumps(dict(tag_name=tag, name=tag, draft=True,
            prerelease='-rc.' in tag, body='Manual OPNsense source distribution. See INSTALL.md inside the archive. '
            'Not an official community package. Verify the SHA-256 checksum before installing.')).encode())
    assets_url = base + '/' + str(existing['id']) + '/assets'
    assets = request(assets_url + '?per_page=100&limit=100')
    files = sorted(Path(directory).iterdir())
    if len(files) != 2 or not any(p.name.endswith('.tar.gz.sha256') for p in files):
        raise ValueError('Expected only the archive and its checksum')
    for path in files:
        data = path.read_bytes()
        old = next((a for a in assets if a['name'] == path.name), None)
        if old:
            # Verify bytes, including private assets, without leaking credentials
            # to a redirected CDN or another origin.
            previous = download_asset(old, provider, api, token)
            if hashlib.sha256(previous).digest() != hashlib.sha256(data).digest():
                raise ValueError('Existing release asset differs; publish a new version, never replace it')
            continue
        if provider == 'github':
            url = existing['upload_url'].split('{', 1)[0] + '?name=' + urllib.parse.quote(path.name)
            request(url, data, content_type='application/octet-stream')
        else:
            boundary = 'openwrt-admin-release-upload'
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; '
                    f'filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
            body += data + f'\r\n--{boundary}--\r\n'.encode()
            request(assets_url, body, content_type='multipart/form-data; boundary=' + boundary)
    # Preserve operator-written release notes. Only finalize drafts after assets.
    if existing['draft']:
        request(base + '/' + str(existing['id']), b'{"draft":false}', method='PATCH')
    print('Release assets verified:', tag)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('provider', choices=['github', 'gitea'])
    p.add_argument('tag')
    p.add_argument('directory', type=Path)
    a = p.parse_args()
    publish(a.provider, os.environ['RELEASE_API'], os.environ['RELEASE_REPO'],
            a.tag, a.directory, os.environ['RELEASE_TOKEN'])
