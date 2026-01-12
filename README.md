# Project Overview

Small, self-contained demos of import hooks, attribute chaining, and runtime mutation.
For education and demos only; do not use in production.

## Demos
- `phantom_import.py` - pattern that hijacks the import system to conjure modules that do not exist on disk.
- `infinite_attribute_chain.py` - pattern that builds infinite attribute chains using `__getattr__` and `__call__`.
- `soul_swap.py` - pattern that hot-swaps a function's `__code__`.
- `transformer_instance.py` - pattern that mutates an instance into a different class via `__class__`.
- `cursed_builtins.py` - pattern that temporarily overrides `builtins.print` to alter output globally.

## Architecture
```mermaid
flowchart LR
  U[User] --> R[Run a demo script]
  R --> PY[Python Runtime]
  PY --> IMP[Import hook: phantom_import.py]
  PY --> ATTR[Attribute chain: infinite_attribute_chain.py]
  PY --> CODE[Code swap: soul_swap.py]
  PY --> CLASS[Class swap: transformer_instance.py]
  PY --> BUILT[Builtins override: cursed_builtins.py]
```

## Run
Run any file directly, for example:
```bash
python infinite_attribute_chain.py
```
