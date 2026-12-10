"""Retain the five highest stable image versions and the latest image."""
import json
import os
import re
import subprocess

repository = os.environ['GITHUB_REPOSITORY']
owner, name = repository.lower().split('/')
endpoint = f'/users/{owner}/packages/container/{name}/versions'
pages = subprocess.check_output(['gh', 'api', '--paginate', '--slurp', endpoint], text=True)
images = [item for page in json.loads(pages) for item in page]
versions = []
for image in images:
    for tag in image['metadata']['container']['tags']:
        match = re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)', tag)
        if match:
            versions.append((tuple(map(int, match.groups())), image['id']))
protected = {image_id for _, image_id in sorted(versions, reverse=True)[:5]}
for image in images:
    tags = image['metadata']['container']['tags']
    if image['id'] in protected or 'latest' in tags:
        continue
    if not tags or any(not re.fullmatch(r'v\d+\.\d+\.\d+', tag) for tag in tags):
        continue
    command = ['gh', 'api', '--method', 'DELETE', f"{endpoint}/{image['id']}"]
    if os.environ.get('CLEANUP_IMAGES') == 'true':
        subprocess.run(command, check=True)
    else:
        print('Would delete image version', image['id'], tags)
