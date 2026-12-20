# ADR 0001 — A Python client built from the API description

Status: accepted. Context: integrators and operators need to drive RustCommerce from Python.
The platform changes often, and its command-line client, `rcom`, already builds its commands
from the API description. A Python library with one hand-written method per endpoint would
always lag behind the server.

## Decisions

**Read the description while running.** The client offers what `GET /api/v1/spec` names,
through the `x-rcom-resource`, `x-rcom-verb` and `x-rcom-lookup` extensions. A new endpoint
needs no release. The description is read as data: its size and the depth of its references are
bounded, paths outside `/api/v1/` are refused, and its `servers` are ignored.

**Pure Python.** Binding the Rust engine of `rcom` would remove duplicated logic, but would
need compiled packages for each platform and would depend on internal crates. The logic is
small enough to write again, and the server was changed so that there is less of it to share:
it publishes a unique name for every operation and describes the parts of every upload.

**One engine, two clients.** Signing, retries, renewal and paging are written once, as
generators that ask for input and output. `Client` and `AsyncClient` only differ in how they
answer.

**Names are decided by the server.** The library never invents a name. A name claimed by two
routes is not offered: a call must never reach the wrong route.

**Two kinds of account, no API key.** A robot signs a client assertion and proves possession
of its key with DPoP. A person approves the client with the device authorization grant, under
the client id `rustcommerce-python`, and the refresh token is kept in the keyring apart from
the one of `rcom`: two programs spending the same single-use token would end the session.

**Dynamic first, types optional.** Responses are dictionaries with attribute access. Type
stubs can be generated for an editor. Validating models built while running were considered
too fragile.

## Consequences

- An editor knows nothing about operations until stubs are generated.
- A mistake in a name is found while running, not before.
- The first call may download the description, which is then cached.
- Renaming an operation on the server breaks the programs that use it: it is a breaking change
  of the API.
