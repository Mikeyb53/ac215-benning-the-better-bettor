# Isolated kind fixture stacks

This local-only Pulumi project has separate `mi-fixture` and `cfb-fixture` stacks.
It renders the existing MI `kind-smoke` and CFB `kind` manifests, with separate
namespaces and ClusterIP services. It is not a preview or test of the GKE Pulumi
programs. Both stacks require an explicitly configured kind kubeconfig whose
current context is `kind-bettor-local` and whose API endpoint is loopback-only.
The namespaces `bettor` and `mi-development` are rejected.

The MI containers run synthetic fixtures. CFB uses dummy API keys and new, empty
local PVCs; live refresh and model calls are not functional. Its MI URLs point
to the fixture namespace. Neither stack creates GCP resources, accesses Cloud SQL,
copies real Secrets, or enables ingestion. MI fixture containers request less memory
than the real services; this is not a capacity or performance test. Local node
memory is still limited, so check existing workloads and available resources first.

Install Pulumi, `uv`, and `kubectl`. Use a private local Pulumi backend and protect
the passphrase and kubeconfig: the provider stores the kubeconfig encrypted in Pulumi
state. The namespace resources are protected against accidental deletion. Do not
destroy a namespace with data without reviewing its contents and removing protection.
Stack configuration files are local and ignored by git.

Each stack needs `component` (`mi` or `cfb`), `namespace`, `miNamespace` and
`kubeconfigPath`. For example, set the MI namespace to `mi-pulumi-fixture` and
the CFB namespace to `bettor-pulumi-fixture`; both stacks must use the same
`miNamespace`. Preview before applying either stack.

To access the fixture deployment without changing the existing NodePorts, run
these commands in separate terminals with your isolated kind kubeconfig:

```sh
kubectl --context kind-bettor-local -n bettor-pulumi-fixture port-forward svc/web 23000:80
kubectl --context kind-bettor-local -n mi-pulumi-fixture port-forward svc/mi-gateway 28080:8080
```

The fixture CFB UI is then at `http://127.0.0.1:23000` and MI at
`http://127.0.0.1:28080`. Synthetic auth tokens are documented in the existing
[kind guide](../kind/README.md). To run the fixture HTTP checks:

```sh
python3 ../../../market-intelligence/scripts/smoke_services.py --url http://127.0.0.1:28080
```

Run local manifest tests with `uv run --frozen python -m unittest discover -s tests -v`.
