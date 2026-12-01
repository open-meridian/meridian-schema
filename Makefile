SHELL := /bin/bash
PY    := python3

# The generated output is vendored under gen/ and reviewed like any other code.
# Regeneration happens in a pinned container, so the host needs only Docker.
GEN_DIR   := gen
SCRATCH   := .codegen-scratch
RUST_VERSION  := 1.90
DOCKER    := DOCKER_BUILDKIT=1 docker

.PHONY: help ci-local ci-local-deep install-hooks ci-mirror-check codegen check-codegen \
        check-pb-compiles check-pb-imports clean contract-diff check-boundaries check-contract \
        typed-operations check-typed-operations check-broker-tables check-refusals check-bus-tables \
        check-constants check-database-rights check-kubernetes-rights check-core-tools check-breaking

help:
	@echo "  make ci-local       run every gate (the pre-push gate, and what CI mirrors)"
	@echo "  make codegen        regenerate Rust and Python bindings into $(GEN_DIR)/"
	@echo "  make check-codegen  fail if $(GEN_DIR)/ is stale against proto/"
	@echo "  make install-hooks  point git at hooks/ so push fires ci-local"
	@echo "  make check-pb-compiles / check-pb-imports   generated output actually works"
	@echo "  make check-boundaries  boundaries/ is what meridian-design generated, unedited"
	@echo "  make check-contract    contract/ is what meridian-design built, unedited, and agrees with boundaries/"
	@echo "  make typed-operations  regenerate operations.proto from contract/ and boundaries/"
	@echo "  make check-typed-operations  fail if operations.proto is stale against them"
	@echo "  make check-broker-tables     the broker's tables' generator: its refusals and rules"
	@echo "  make check-refusals          the refusals' generator: its refusals and rules"
	@echo "  make check-bus-tables        the bus's tables' generator: its refusals and rules"
	@echo "  make check-constants         the constants' generator: its refusals and rules"
	@echo "  make check-database-rights   the database rights' generator: its refusals and rules"
	@echo "  make check-kubernetes-rights the Kubernetes rights' generator: its refusals and rules"
	@echo "  make check-core-tools        core's tools' generator: its refusals and rules"
	@echo "  make check-breaking         proto/ breaks the wire only as proto/expected-breaks.txt lists"

# Local green is the completion signal; CI is confirmation.
ci-local: contract-diff ci-mirror-check check-codegen check-pb-compiles check-pb-imports check-boundaries check-contract check-typed-operations check-broker-tables check-refusals check-bus-tables check-constants check-database-rights check-kubernetes-rights check-core-tools check-breaking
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

# The typed operations: the plugin service in operations.proto, the sidecar's
# operations.rs in meridian-core and the SDK's operations.py and role bases in
# meridian-python, all generated by codegen/typed_operations.py from contract/
# and boundaries/ alone. Here only operations.proto is written and compared;
# each other repository compares its own files. The generator runs in the
# pinned Python with the protobuf runtime (python-gen's grpcio-tools). Its
# inputs are copied into the image, never bind-mounted, and the proto comes
# back on stdout.
OPERATIONS_PROTO := proto/meridian/plugin/v1/operations.proto
TYPED_IMAGE = $(DOCKER) build -q -f Dockerfile.codegen --target typed-operations .

typed-operations:
	@image=$$($(TYPED_IMAGE)) || { echo "typed-operations: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" sh -c 'python codegen/typed_operations.py --schema /tmp/out >&2 \
		&& cat /tmp/out/$(OPERATIONS_PROTO)' > $(OPERATIONS_PROTO).tmp \
		&& mv $(OPERATIONS_PROTO).tmp $(OPERATIONS_PROTO) \
		|| { rm -f $(OPERATIONS_PROTO).tmp; exit 1; }
	@echo "typed-operations: wrote $(OPERATIONS_PROTO); run 'make codegen' for gen/"

# The self-test proves the generator's refusals, and that its output is a
# fixpoint: generate, rebuild the descriptor set over the generated proto,
# generate again.
check-typed-operations:
	@image=$$($(TYPED_IMAGE)) || { echo "check-typed-operations: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/typed_operations.py --self-test \
		&& docker run --rm "$$image" python codegen/typed_operations.py --schema . --check

# The broker's tables and the refusal statuses: meridian-core's
# broker_tables.rs and refusals.rs, generated by codegen/broker_tables.py and
# codegen/refusals.py from contract/ (and boundaries/, for the tables) alone.
# No file here is generated, so only the self-tests run: each refusal and rule
# on a planted bundle, then this contract/ generated in any order and held by
# --check to one changed byte. Core writes and compares its own files.
check-broker-tables:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target broker-tables .) \
		|| { echo "check-broker-tables: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/broker_tables.py --self-test

check-refusals:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target refusals .) \
		|| { echo "check-refusals: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/refusals.py --self-test

# The bus's tables: meridian-core's bus_tables.rs, generated by
# codegen/bus_tables.py from contract/ and boundaries/ alone: each request's
# topic and routing, the stamped fields and the directed events. As above,
# only its self-test runs here; core writes and compares its own file.
check-bus-tables:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target bus-tables .) \
		|| { echo "check-bus-tables: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/bus_tables.py --self-test

# The constants: meridian-core's constants.rs, and with --python-out and
# --vectors-out a Python module and the bundle's vectors, generated by
# codegen/constants.py from contract/ alone. Only its self-test runs here;
# each repository writes and compares its own files.
check-constants:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target constants .) \
		|| { echo "check-constants: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/constants.py --self-test

# The database rights: meridian-core's deploy/chart/files/database-logins.json,
# generated by codegen/database_rights.py from contract/ alone: each login's
# grants, and a component's own login its connections. Only its self-test
# runs here; core writes and compares its own file.
check-database-rights:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target database-rights .) \
		|| { echo "check-database-rights: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/database_rights.py --self-test

# The Kubernetes rights: meridian-core's deploy/chart/files/kubernetes-roles.json,
# generated by codegen/kubernetes_rights.py from contract/ alone: each service
# account's rules, as its Role gives them. Only its self-test runs here; core
# writes and compares its own file.
check-kubernetes-rights:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target kubernetes-rights .) \
		|| { echo "check-kubernetes-rights: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/kubernetes_rights.py --self-test

# Core's tools: meridian-core's crates/dashboard/src/mcp/core_tools.rs,
# generated by codegen/core_tools.py from contract/ alone: each tool's table
# part, the tools that can be prepared and each area's gate. Only its
# self-test runs here; core writes and compares its own file.
check-core-tools:
	@image=$$($(DOCKER) build -q -f Dockerfile.codegen --target core-tools .) \
		|| { echo "check-core-tools: the pinned image did not build" >&2; exit 1; }; \
	docker run --rm "$$image" python codegen/core_tools.py --self-test

# buf breaking over proto/, against the base: the merge base of HEAD and
# BREAKING_MAIN, which must be one commit. The base's proto/ is extracted on
# the host by git archive and copied into the image as a build context, never
# bind-mounted, and the steps' output comes back as a tar on stdout.
# tools/check_breaking.py compares it with proto/expected-breaks.txt, and
# tools/check_contract.py holds each proto's descriptor, as that buf built it,
# to its digest in contract/contract.json. A stale origin/main can miss a
# break here; CI fetches it fresh.
BREAKING_MAIN ?= origin/main

check-breaking:
	@$(PY) tools/check_breaking.py --self-test
	@set -o pipefail; \
	base=$$($(PY) tools/check_breaking.py --resolve --main $(BREAKING_MAIN)) || exit 1; \
	rm -rf .scratch/breaking && mkdir -p .scratch/breaking/base .scratch/breaking/out \
	&& git archive "$$base" proto | tar -x -C .scratch/breaking/base \
	&& image=$$($(DOCKER) build -q -f Dockerfile.codegen --target breaking \
		--build-context breaking-base=.scratch/breaking/base/proto .) \
	&& docker run --rm --entrypoint tar "$$image" -c -C /out . | tar -x -C .scratch/breaking/out \
	|| { echo "check-breaking: the pinned buf's image did not build or run" >&2; rm -rf .scratch/breaking; exit 1; }; \
	$(PY) tools/check_breaking.py --base "$$base" --results .scratch/breaking/out \
	&& $(PY) tools/check_contract.py --contract contract --boundaries boundaries --proto proto \
		--descriptors .scratch/breaking/out/head.binpb; \
	status=$$?; rm -rf .scratch/breaking; exit $$status

install-hooks:
	@git config core.hooksPath hooks
	@echo "hooks installed: git push now runs 'make ci-local' first"

clean:
	@rm -rf $(SCRATCH)
