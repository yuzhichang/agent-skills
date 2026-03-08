#!/usr/bin/env python3
"""
check_registry_mirrors.py - Check all Docker registry mirror caches

Automatically discovers and reports status of all Docker registry mirrors
running on the system. Works with any registry:2 container named *-mirror.

Usage:
    check_registry_mirrors.py [--all]

Options:
    --all    Check all registry:2 containers, not just those named *-mirror

Output:
    - Container status and port mappings
    - Cache size and location (auto-detected from mounts)
    - List of cached images
    - Storage summary
    - Orphaned layers detection
    - Recent cache activity logs

Requirements:
    - Docker CLI
    - Python 3.6+

Author: Claude Code
Version: 2.5 (Added: Show per-architecture cache status for multi-arch images)
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime


def run_command(cmd):
    """Run shell command and return output."""
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=False)
        return result.stdout.strip(), result.returncode
    except Exception as e:
        return "", 1


def get_mirror_containers(check_all=False):
    """Get list of mirror containers."""
    if check_all:
        cmd = "docker ps --format '{{.Names}}' --filter 'ancestor=registry:2'"
    else:
        cmd = "docker ps --format '{{.Names}}' | grep 'mirror$' || true"

    output, _ = run_command(cmd)
    containers = [c for c in output.split('\n') if c and c not in ['registry', 'registryctl']]
    return containers


def get_container_info(container):
    """Get detailed container information."""
    inspect_cmd = f"docker inspect {container}"
    output, rc = run_command(inspect_cmd)
    if rc != 0:
        return None

    try:
        info = json.loads(output)[0]
        return {
            'name': container,
            'status': info['State']['Status'],
            'mounts': info.get('Mounts', []),
            'ports': info.get('NetworkSettings', {}).get('Ports', {})
        }
    except:
        return None


def find_data_dir(mounts):
    """Find registry data directory from mounts."""
    for mount in mounts:
        source = mount.get('Source', '')
        if not source or not Path(source).is_dir():
            continue

        # Check various possible structures
        data_dir = Path(source)
        if (data_dir / 'docker' / 'registry' / 'v2' / 'repositories').exists():
            return str(data_dir)
        elif (data_dir / 'data' / 'docker' / 'registry' / 'v2' / 'repositories').exists():
            return str(data_dir / 'data')
        elif (data_dir / 'data').exists():
            return str(data_dir / 'data')

    return None


def get_dir_size(path):
    """Get directory size in human-readable format."""
    cmd = f"du -sh '{path}' 2>/dev/null | cut -f1"
    output, _ = run_command(cmd)
    return output or '0'


def get_image_real_size(repo_dir, blobs_dir):
    """Calculate actual image size by summing all referenced blobs."""
    import re
    import json
    import platform as platform_module

    # Get current system architecture
    system_arch = platform_module.machine().lower()
    arch_map = {
        'x86_64': 'amd64',
        'aarch64': 'arm64',
        'armv7l': 'arm',
        'armv6l': 'arm'
    }
    normalized_arch = arch_map.get(system_arch, system_arch)

    # Find all referenced blob hashes in this repository from link files
    cmd = f"find '{repo_dir}' -name 'link' -exec cat {{}} \\; 2>/dev/null"
    output, _ = run_command(cmd)

    # Extract unique sha256 hashes from link files
    blob_hashes = set()
    for match in re.finditer(r'sha256:([a-f0-9]{64})', output):
        blob_hashes.add(match.group(1))

    # Track per-architecture status
    arch_status = {}  # {arch: {'cached': bool, 'layers': int, 'size': int, 'missing': int}}

    # Also parse manifests to get layer digests (more accurate)
    # Find all manifest blobs referenced by tags
    manifests_dir = repo_dir / '_manifests' / 'revisions' / 'sha256'
    if manifests_dir.exists():
        for manifest_hash_dir in manifests_dir.iterdir():
            if manifest_hash_dir.is_dir():
                # Read the manifest blob to get actual layer digests
                manifest_blob = blobs_dir / manifest_hash_dir.name[:2] / manifest_hash_dir.name / 'data'
                if manifest_blob.exists():
                    try:
                        manifest_content = manifest_blob.read_text()
                        manifest = json.loads(manifest_content)

                        # Handle both manifest lists and regular manifests
                        if 'manifests' in manifest:
                            # Manifest list / index - check each architecture
                            for m in manifest.get('manifests', []):
                                plat = m.get('platform', {})
                                manifest_arch = plat.get('architecture', '').lower()
                                os_type = plat.get('os', 'linux').lower()
                                variant = plat.get('variant', '').lower()

                                # Create architecture key
                                arch_key = f"{manifest_arch}"
                                if variant:
                                    arch_key += f"/{variant}"

                                digest = m.get('digest', '').split(':')[1]
                                if digest:
                                    blob_hashes.add(digest)

                                    # Parse the referenced manifest to get layers
                                    ref_manifest_blob = blobs_dir / digest[:2] / digest / 'data'

                                    # Track blobs for this architecture
                                    arch_blobs = set()
                                    arch_size = 0
                                    arch_missing = 0

                                    # Try to parse the manifest if it exists
                                    if ref_manifest_blob.exists():
                                        try:
                                            ref_manifest = json.loads(ref_manifest_blob.read_text())

                                            # Add config blob
                                            config_digest = ref_manifest.get('config', {}).get('digest', '').split(':')[1]
                                            if config_digest:
                                                arch_blobs.add(config_digest)
                                                blob_hashes.add(config_digest)

                                            # Add layer blobs
                                            for layer in ref_manifest.get('layers', []):
                                                layer_digest = layer.get('digest', '').split(':')[1]
                                                if layer_digest:
                                                    arch_blobs.add(layer_digest)
                                                    blob_hashes.add(layer_digest)

                                            # Check which blobs exist
                                            for blob_hash in arch_blobs:
                                                blob_file = blobs_dir / blob_hash[:2] / blob_hash / 'data'
                                                if blob_file.exists():
                                                    try:
                                                        arch_size += blob_file.stat().st_size
                                                    except:
                                                        pass
                                                else:
                                                    arch_missing += 1

                                            arch_status[arch_key] = {
                                                'layers': len(arch_blobs),
                                                'size': arch_size,
                                                'missing': arch_missing,
                                                'cached': arch_missing == 0,
                                                'is_current': manifest_arch == normalized_arch
                                            }
                                        except:
                                            # Manifest exists but can't parse
                                            arch_status[arch_key] = {
                                                'layers': 0,
                                                'size': 0,
                                                'missing': -1,  # Error parsing
                                                'cached': False,
                                                'is_current': manifest_arch == normalized_arch
                                            }
                                    else:
                                        # Manifest blob doesn't exist - completely missing
                                        arch_status[arch_key] = {
                                            'layers': 0,
                                            'size': 0,
                                            'missing': -1,  # Entire manifest missing
                                            'cached': False,
                                            'is_current': manifest_arch == normalized_arch
                                        }

                        # Regular manifest or already parsed referenced manifest
                        if 'layers' in manifest:
                            # Add config blob
                            config_digest = manifest.get('config', {}).get('digest', '').split(':')[1]
                            if config_digest:
                                blob_hashes.add(config_digest)
                            # Add layer blobs
                            for layer in manifest.get('layers', []):
                                layer_digest = layer.get('digest', '').split(':')[1]
                                if layer_digest:
                                    blob_hashes.add(layer_digest)
                    except:
                        pass

    # Calculate total size of all referenced blobs and track missing ones
    total_size = 0
    missing_blobs = []
    for blob_hash in blob_hashes:
        blob_file = blobs_dir / blob_hash[:2] / blob_hash / 'data'
        if blob_file.exists():
            try:
                total_size += blob_file.stat().st_size
            except:
                pass
        else:
            missing_blobs.append(blob_hash)

    # Determine if image is complete
    # If we have missing blobs AND total size is very small (< 100K), it's likely just manifests
    is_complete = len(missing_blobs) == 0
    is_manifest_only = len(missing_blobs) > 0 and total_size < 100000

    return total_size, len(blob_hashes), is_complete, is_manifest_only, len(missing_blobs), arch_status


def list_cached_images(data_dir):
    """List all cached repositories with their tags and real sizes."""
    repos_dir = Path(data_dir) / 'docker' / 'registry' / 'v2' / 'repositories'
    blobs_dir = Path(data_dir) / 'docker' / 'registry' / 'v2' / 'blobs' / 'sha256'

    if not repos_dir.exists() or not blobs_dir.exists():
        return []

    images = []
    for namespace in repos_dir.iterdir():
        if not namespace.is_dir():
            continue

        for repo in namespace.iterdir():
            if not repo.is_dir():
                continue

            # Get all tags for this repo
            tags_dir = repo / '_manifests' / 'tags'
            tags = []
            if tags_dir.exists():
                for tag_dir in tags_dir.iterdir():
                    if tag_dir.is_dir():
                        tags.append(tag_dir.name)

            # Format tag string
            if tags:
                tag_str = ','.join(tags)
            else:
                tag_str = '(no tags)'

            # Get REAL size by calculating referenced blob sizes
            size_bytes, layer_count, is_complete, is_manifest_only, missing_count, arch_status = \
                get_image_real_size(repo, blobs_dir)
            size = format_size(size_bytes)

            # Get namespace/name
            rel_path = repo.relative_to(repos_dir)
            images.append((rel_path, tag_str, size, size_bytes, layer_count,
                          is_complete, is_manifest_only, missing_count, arch_status))

    # Sort by size (largest first)
    images.sort(key=lambda x: x[3], reverse=True)
    return images


def check_orphaned_layers(data_dir):
    """Check for orphaned (unreferenced) layers."""
    blobs_dir = Path(data_dir) / 'docker' / 'registry' / 'v2' / 'blobs' / 'sha256'
    repos_dir = Path(data_dir) / 'docker' / 'registry' / 'v2' / 'repositories'

    if not blobs_dir.exists():
        return None, "No blobs directory found"

    # Get all blobs
    all_blobs = set()
    for prefix_dir in blobs_dir.iterdir():
        if not prefix_dir.is_dir():
            continue
        for blob_file in prefix_dir.iterdir():
            if blob_file.is_dir():
                all_blobs.add(blob_file.name)

    # Get all referenced blobs
    referenced_blobs = set()
    if repos_dir.exists():
        cmd = f"find '{repos_dir}' -name 'link' -exec cat {{}} \\; 2>/dev/null"
        output, _ = run_command(cmd)

        # Extract sha256 hashes from link files
        import re
        for match in re.finditer(r'sha256:([a-f0-9]{64})', output):
            referenced_blobs.add(match.group(1))

    # Find orphaned
    orphaned = all_blobs - referenced_blobs

    return {
        'total': len(all_blobs),
        'referenced': len(referenced_blobs),
        'orphaned_count': len(orphaned),
        'orphaned_list': sorted(orphaned)
    }, None


def format_size(bytes_size):
    """Convert bytes to human-readable format."""
    if bytes_size == 0:
        return "0B"

    for unit in ['B', 'K', 'M', 'G', 'T']:
        if abs(bytes_size) < 1024.0:
            if bytes_size < 10:
                return f"{bytes_size:.1f}{unit}"
            else:
                return f"{bytes_size:.0f}{unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f}P"


def main():
    parser = argparse.ArgumentParser(description='Check Docker registry mirror caches')
    parser.add_argument('--all', '-a', action='store_true', help='Check all registry:2 containers')
    args = parser.parse_args()

    # Print header
    print("=" * 40)
    print("Registry Mirror Caches Report")
    print(f"Host: {Path('/etc/hostname').read_text().strip()} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 40)
    print()

    # Get containers
    containers = get_mirror_containers(args.all)

    if not containers:
        print("No mirror containers found")
        print()
        print("Tip: Ensure mirror containers are named with -mirror suffix or use --all flag")
        sys.exit(1)

    # Process each container
    for container in containers:
        info = get_container_info(container)
        if not info:
            continue

        # Get display name
        display_name = container
        if container == 'docker-hub-mirror':
            display_name = 'Docker Hub'
        elif container.endswith('-mirror'):
            display_name = container[:-7]

        print(f"[{display_name} Mirror]")
        print(f"  Container: {container}")
        print(f"  Status: {info['status']}")

        # Ports
        ports = info['ports']
        if ports:
            print("  Ports:")
            for port, bindings in ports.items():
                if bindings:
                    for binding in bindings:
                        print(f"    {binding['HostPort']}->{port}")

        # Find data directory
        data_dir = find_data_dir(info['mounts'])
        if data_dir:
            size = get_dir_size(data_dir)
            print(f"  Data: {data_dir}")
            print(f"  Cache Size: {size}")

            # List cached images
            images = list_cached_images(data_dir)
            if images:
                print("  Cached Images:")
                total_cached = 0
                incomplete_count = 0
                for rel_path, tag_str, size, size_bytes, layer_count, \
                    is_complete, is_manifest_only, missing_count, arch_status in images[:20]:

                    # Build status indicator
                    status_indicator = ""
                    if not is_complete:
                        incomplete_count += 1
                        if is_manifest_only:
                            status_indicator = " ⚠️ [INCOMPLETE: manifest only]"
                        else:
                            status_indicator = f" ⚠️ [INCOMPLETE: {missing_count} layers missing]"

                    print(f"    - {rel_path}:{tag_str} ({size}, {layer_count} layers){status_indicator}")

                    # Show per-architecture breakdown if multi-arch
                    if arch_status and len(arch_status) > 1:
                        print(f"      Architectures:")
                        for arch, info in sorted(arch_status.items()):
                            current_marker = " ★" if info.get('is_current') else ""
                            cached_marker = "✓" if info['cached'] else "✗"
                            arch_size = format_size(info['size'])

                            if info['missing'] == -1:
                                status_text = "manifest not cached"
                            elif info['missing'] > 0:
                                status_text = f"{info['layers']} layers, {info['missing']} missing"
                            else:
                                status_text = f"{info['layers']} layers"

                            print(f"        {cached_marker} {arch}{current_marker}: {arch_size} ({status_text})")

                    total_cached += size_bytes
                if len(images) > 20:
                    print(f"    ... and {len(images) - 20} more (total: {len(images)})")
                print(f"  Total cached image data: {format_size(total_cached)}")
                if incomplete_count > 0:
                    print(f"  Warning: {incomplete_count} image(s) are incomplete!")
                print(f"  ★ = current system architecture")

        print()

    # Container status summary
    print("=" * 40)
    print("Container Status Summary")
    print("=" * 40)
    cmd = "docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' | grep -E '(NAMES|mirror)' || true"
    output, _ = run_command(cmd)
    print(output)
    print()

    # Storage summary
    print("=" * 40)
    print("Storage Summary")
    print("=" * 40)
    for container in containers:
        info = get_container_info(container)
        if not info:
            continue
        data_dir = find_data_dir(info['mounts'])
        if data_dir:
            size = get_dir_size(data_dir)
            print(f"{size}\t{data_dir}")
    print()

    # Orphaned layers check
    print("=" * 40)
    print("Orphaned Layers Check")
    print("=" * 40)
    for container in containers:
        info = get_container_info(container)
        if not info:
            continue

        print(f"[{container}]")

        data_dir = find_data_dir(info['mounts'])
        if not data_dir:
            print("  Unable to access registry data")
            print()
            continue

        result, error = check_orphaned_layers(data_dir)
        if error:
            print(f"  {error}")
            print()
            continue

        if result['orphaned_count'] > 0:
            print(f"  ⚠️  Found {result['orphaned_count']} orphaned layer(s):")

            # Show first 5 with sizes
            blobs_dir = Path(data_dir) / 'docker' / 'registry' / 'v2' / 'blobs' / 'sha256'
            total_size = 0
            for i, blob_hash in enumerate(sorted(result['orphaned_list'])[:5]):
                blob_file = blobs_dir / blob_hash[:2] / blob_hash / 'data'
                if blob_file.exists():
                    size = blob_file.stat().st_size
                    total_size += size
                    size_hr = format_size(size)
                    print(f"    - {blob_hash[:12]}... ({size_hr})")

            if result['orphaned_count'] > 5:
                print(f"    ... and {result['orphaned_count'] - 5} more")

            size_hr = format_size(total_size)
            print(f"  Total orphaned: ~{size_hr}")
            print(f"  💡 Run 'docker exec {container} registry garbage-collect /etc/docker/registry/config.yml' to clean up")
        else:
            print(f"  ✓ No orphaned layers found (all {result['total']} blobs are referenced)")

        print()

    # Recent activity
    print("=" * 40)
    print("Recent Cache Activity (Last 5)")
    print("=" * 40)
    for container in containers:
        if container in ['registry', 'registryctl']:
            continue

        print(f"[{container}]")
        cmd = f"docker logs {container} 2>&1 | grep 'Adding new scheduler' | tail -5 || true"
        output, _ = run_command(cmd)

        if output.strip():
            for line in output.split('\n'):
                # Extract timestamp and image
                import re
                ts_match = re.search(r'\d{4}-\d{2}-\d{2}T[\d:]+', line)
                img_match = re.search(r'library/(\S+)@', line)

                if img_match:
                    img = img_match.group(1)
                    ts = ts_match.group(0) if ts_match else "N/A"
                    print(f"  - {img} ({ts})")
        else:
            print("  No recent activity")

        print()

    print("=" * 40)


if __name__ == '__main__':
    main()
