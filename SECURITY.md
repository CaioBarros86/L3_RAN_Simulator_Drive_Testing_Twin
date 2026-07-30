# Public repository security policy

Only source code, public documentation, and synthetic simulation data belong in
this repository. Never publish real site identifiers, network coordinates,
subscriber data, corporate documents, tenant metadata, credentials, personal
paths, logs, caches, or compiled bytecode.

Every ZIP must be rebuilt from reviewed source and scanned before publication.
Office/PDF metadata and notebook outputs must also be checked. If exposure
occurs, clean the current tree and every public Git ref, then request hosting
provider cache/object purging when appropriate.
