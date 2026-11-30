SHELL := /bin/bash
PY    := python3

# The generated output is vendored under gen/ and reviewed like any other code.
# Regeneration happens in a pinned container, so the host needs only Docker.
GEN_DIR   := gen
SCRATCH   := .codegen-scratch
RUST_VERSION  := 1.90
DOCKER    := DOCKER_BUILDKIT=1 docker

.PHONY: help ci-local ci-local-deep install-hooks ci-mirror-check codegen check-codegen \
        check-pb-compiles check-pb-imports clean contract-diff check-boundaries check-contract

help:
	@echo "  make ci-local       run every gate (the pre-push gate, and what CI mirrors)"
	@echo "  make codegen        regenerate Rust and Python bindings into $(GEN_DIR)/"
	@echo "  make check-codegen  fail if $(GEN_DIR)/ is stale against proto/"
	@echo "  make install-hooks  point git at hooks/ so push fires ci-local"
	@echo "  make check-pb-compiles / check-pb-imports   generated output actually works"
	@echo "  make check-boundaries  boundaries/ is what meridian-design generated, unedited"
	@echo "  make check-contract    contract/ is what meridian-design built, unedited, and agrees with boundaries/"

# Local green is the completion signal; CI is confirmation.
ci-local: contract-diff ci-mirror-check check-codegen check-pb-compiles check-pb-imports check-boundaries check-contract
	@echo
	@echo "ci-local: GREEN"

ci-local-deep: ci-local

ci-mirror-check:
	@$(PY) tools/ci_mirror_check.py --repo-root .

# ADR 005 in meridian-design. Contract-tier changes declare themselves in a
# commit trailer. Reads what changed on disk, so no tool or session root
# avoids it -- which is the whole reason it exists alongside the hook.
contract-diff:
	@$(PY) tools/check_contract_diff.py --self-test
	@$(PY) tools/check_contract_diff.py --repo-root .

# Regenerate in place. The only sanctioned way to change anything under gen/.
codegen:
	@rm -rf $(GEN_DIR)
	@$(DOCKER) build -f Dockerfile.codegen --target export \
		--output type=local,dest=$(GEN_DIR) .
	@echo "codegen: wrote $(GEN_DIR)/rust and $(GEN_DIR)/python"

# Generate into a scratch directory and compare. Vendored output that does not
# match a fresh generation is either a stale checkout or a hand-edit, and both
# are the same bug: something downstream is building against types the schema
# does not describe.
check-codegen:
	@rm -rf $(SCRATCH)
	@$(DOCKER) build -f Dockerfile.codegen --target export \
		--output type=local,dest=$(SCRATCH) . >/dev/null 2>&1 \
		|| { echo "check-codegen: generation failed; run 'make codegen' to see why" >&2; exit 1; }
	@if diff -r -q $(GEN_DIR) $(SCRATCH) >/dev/null 2>&1; then \
		rm -rf $(SCRATCH); \
		echo "check-codegen OK: $(GEN_DIR)/ matches a fresh generation"; \
	else \
		echo "check-codegen FAILED: $(GEN_DIR)/ is stale or hand-edited" >&2; \
		diff -r $(GEN_DIR) $(SCRATCH) | head -40 >&2; \
		rm -rf $(SCRATCH); \
		echo >&2; \
		echo "Run 'make codegen' and commit the result. Never edit $(GEN_DIR)/ by hand." >&2; \
		exit 1; \
	fi

# Generated output that does not build is worse than none: it fails downstream,
# far from the schema change that caused it. Both checks are cheap and run here.
check-pb-compiles:
	@$(DOCKER) build -f Dockerfile.codegen --target pb-check . >/dev/null 2>&1 \
		|| { echo "check-pb-compiles FAILED: generated Rust does not compile;" >&2; \
		     echo "  see it with: DOCKER_BUILDKIT=1 docker build -f Dockerfile.codegen --target pb-check ." >&2; \
		     exit 1; }
	@echo "check-pb-compiles OK: generated Rust crate builds"

check-pb-imports:
	@$(DOCKER) build -f Dockerfile.codegen --target pb-imports . >/dev/null 2>&1 \
		|| { echo "check-pb-imports FAILED: generated Python does not import or round-trip;" >&2; \
		     echo "  see it with: DOCKER_BUILDKIT=1 docker build -f Dockerfile.codegen --target pb-imports --progress=plain ." >&2; \
		     exit 1; }
	@echo "check-pb-imports OK: generated package imports and messages round-trip"

# boundaries/ is generated in meridian-design, which is private, so it cannot
# be regenerated here as gen/ is. The generator writes each file's digest
# beside it, and this holds the files to them; that they are what design's
# sources generate is design's check-boundaries, reading this repository.
check-boundaries:
	@$(PY) tools/check_boundaries.py --self-test
	@$(PY) tools/check_boundaries.py --dir boundaries

# contract/, the contract bundle, is built in meridian-design from its contract
# registry, which is private, so it cannot be rebuilt here either. Its
# manifest, contract.json, holds every file's digest, boundaries/ files' and
# each proto's as built into descriptors.binpb; this holds contract/ to it,
# and holds requests.json to boundaries/operations.json. That the bundle is
# what the registry builds is design's check.
check-contract:
	@$(PY) tools/check_contract.py --self-test
	@$(PY) tools/check_contract.py --contract contract --boundaries boundaries --proto proto

install-hooks:
	@git config core.hooksPath hooks
	@echo "hooks installed: git push now runs 'make ci-local' first"

clean:
	@rm -rf $(SCRATCH)
