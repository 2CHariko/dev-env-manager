# Windows guide

Start with the [quick start](../../README.md), [command examples](../../references/commands.md), [configuration](../../references/configuration.md) and [migration and recovery](../../references/operations.md).

## Shared workspace

Start small. Inspect scan and doctor, compare requirements, and register existing tools before downloading duplicates. Prefer hybrid with separate Gradle homes for unrelated projects. Use a precise version for reproducibility. Check env and run the tool's version command, then a real build. Visual Studio installations may already own devenv.exe. Invoke the Python entry point directly in that case. Registering cl.exe does not replace the Visual Studio developer prompt.

## Disk analysis

NTFS allocation excludes reparse points and metadata. One file ID is charged once, to its first directory. Deep mode hashes same-sized files over the selected minimum. Recorded scans cache digests by ID, change time and length. Metadata is walked again to catch additions and deletions. Choose fresh verification before changing anything. The HTML report works offline. A duplicate or a large cache can be required by active projects.

## Providers

Add a release catalog and Windows executable map entry in the providers and detect modules. Return tool, version, HTTPS URL and upstream digest. Keep downloads inside the configured cache and verify before unpacking. For native managers isolate their state. Add an isolated smoke case covering install, doctor, removal and rollback. Never run arbitrary installer hooks from a project file.

## Troubleshooting

Use --verbose locally. Check network settings and available disk on checksum failures. Retry with a fresh verified archive. Do not lower integrity controls. On version conflicts inspect config origins, tool locks, project scripts and registered paths. Use an initialized, writable workspace. Avoid concurrent external modifications and back up before changing settings.
