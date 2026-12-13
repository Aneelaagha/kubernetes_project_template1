# Services

One folder per service, each with a `values.yaml` (and usually a `catalog-info.yaml`).
Merging a new folder deploys it to the `<name>-<environment>` namespace.
The console's "Ship a service" form and the Backstage template both produce these files.
