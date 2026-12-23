# syntax=docker/dockerfile:1
# -----------------------------------------------------------------------------
# ucie2-pipe7-bridge — license-free SV-UVM-on-Verilator gate (Railway / CI).
#
# Reproduces the heavy UVM gate that cannot run on the ~8 GB local host: builds
# UVM-capable Verilator from source (the apt Verilator can't elaborate UVM), then
# runs `make uvm` (gen-vectors + lint + --binary build + run, UVM_ERROR-gated) --
# the same canonical target CI runs.
#
#   Build:  docker build -t ucie2-pipe7-uvm .
#   Run  :  docker run --rm ucie2-pipe7-uvm            # full UVM gate
#           docker run --rm ucie2-pipe7-uvm verilator --version
#   Railway: batch / run-to-completion job (service ucie2-pipe7-bridge in dv-swarm-kit's .railway/railway.ts).
# -----------------------------------------------------------------------------

# ---- Stage 1: build UVM-capable Verilator from source -----------------------
FROM ubuntu:24.04 AS verilator-build
ARG VERILATOR_REF=v5.050
ARG VERILATOR_PREFIX=/opt/verilator
ARG VL_BUILD_JOBS=2
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      git help2man perl python3 make autoconf g++ flex bison ccache \
      libgoogle-perftools-dev numactl perl-doc libfl2 libfl-dev \
      zlib1g zlib1g-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch "${VERILATOR_REF}" \
      https://github.com/verilator/verilator /tmp/verilator-src
WORKDIR /tmp/verilator-src
RUN autoconf \
    && ./configure --prefix="${VERILATOR_PREFIX}" \
    && make -j"${VL_BUILD_JOBS}" \
    && make install
# `make install` skips test_regress/; keep the bundled Accellera UVM library next
# to the install so UVM_HOME is self-contained in the image.
RUN mkdir -p "${VERILATOR_PREFIX}/uvm" \
    && cp -a test_regress/t/uvm/. "${VERILATOR_PREFIX}/uvm/"

# ---- Stage 2: runtime image that builds + runs the UVM env ------------------
FROM ubuntu:24.04 AS tools
ARG VERILATOR_PREFIX=/opt/verilator
ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 PYTHONIOENCODING=UTF-8 PYTHONUTF8=1
# `gtkwave` is here for its CLI `fst2vcd` only -- the engine behind the off-gate
# `make wave-check` layout drift-guard (Phase G increment 3) and the one-shot
# FST -> VCD conversion `make wave-web` does at bundle time (increment 4). This
# is a headless batch image, so the GUI half is never used; nothing in the gate
# (lint/pyuvm/fcov/uvm/trace-compare) touches it. apt.
# `iverilog` (apt Icarus 12 on 24.04) is the independent engine of the functional-coverage tier (`make fcov`);
# `python3-dev` provides libpython3.12.so, which cocotb's simulator plugin loads (else find_libpython fails).
RUN apt-get update && apt-get install -y --no-install-recommends \
      g++ make perl python3 python3-dev python3-pip ccache z3 yosys git gtkwave iverilog \
      libgoogle-perftools-dev zlib1g zlib1g-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# SymbiYosys (github.com/YosysHQ/sby) is pure Python -- `make install` just
# copies sbysrc/*.py into place, so a shallow clone is fast (no compile). It
# needs the `click` module at runtime. This is the formal tier (Phase F
# increment 3, `make formal`).
# cocotb + pyuvm + cocotb_coverage: the PyUVM tier, its RTL line coverage and the fcov tier, so the Railway batch
# measures pyuvm / fcov / coverage / trace-compare too (the same pins as metrics-autocommit.yml; cocotb_coverage
# needs the cocotb 1.9.x line, which runs on the from-source Verilator below).
RUN pip3 install --break-system-packages --no-cache-dir \
      "cocotb==1.9.2" "cocotb_coverage==1.2.0" "pyuvm==4.0.1"
RUN pip3 install --break-system-packages --no-cache-dir click \
    && git clone https://github.com/YosysHQ/sby /tmp/sby && git -C /tmp/sby checkout 79fc9eddca5e33a28cc2f2cd19c9825efd9a7255 \
    && make -C /tmp/sby install \
    && rm -rf /tmp/sby
COPY --from=verilator-build /opt/verilator /opt/verilator
# Leave VERILATOR_ROOT unset (a stale value hard-errors the launcher, which
# derives its root from its own path). The entrypoint unsets it defensively too.
ENV VERILATOR="${VERILATOR_PREFIX}/bin/verilator" \
    UVM_HOME="${VERILATOR_PREFIX}/uvm" \
    PATH="${VERILATOR_PREFIX}/bin:${PATH}"
# Serialize the --binary UVM precompiled-header compile (several GB per job).
ENV BUILD_JOBS=1
# dv-swarm-kit: Claude Code CLI + git + gh for swarm runs (devcontainer, swarm workflow, Railway swarm service).
ARG WITH_CLAUDE=0
ARG CLAUDE_CODE_VERSION=2.1.322   # pinned: bump on purpose, in a PR
ARG NODE_MAJOR=22                 # Node.js from NodeSource; Claude Code needs >= 22 (Ubuntu ships 18)
RUN if [ "$WITH_CLAUDE" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg git gh \
      && install -d -m 0755 /etc/apt/keyrings \
      && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg \
      && echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main" \
           > /etc/apt/sources.list.d/nodesource.list \
      && apt-get update && apt-get install -y --no-install-recommends nodejs \
      && npm install -g @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION} \
      && claude --version && rm -rf /var/lib/apt/lists/*; \
    fi

# --- uvm: toolchain (`tools`, also the devcontainer target) + this repo ---------------------------------
FROM tools AS uvm

WORKDIR /work
COPY . /work
# dv-swarm-kit scripts (entrypoint, swarm, provider switch) run from the repo copy.
RUN chmod +x /work/docker/*.sh
# Fail fast if the toolchain is incomplete.
RUN "${VERILATOR}" --version \
    && test -f "${UVM_HOME}/uvm_pkg_all_v2020_3_1_dpi.svh" \
    && test -f "${UVM_HOME}/v2020_3_1/dpi/uvm_dpi.cc" \
    && z3 --version \
    && yosys -V \
    && command -v fst2vcd >/dev/null \
    && sby --help >/dev/null \
    && python3 -c "import click"
ENTRYPOINT ["/work/docker/entrypoint.sh"]
CMD []


# dv-swarm-kit: the swarm workflow builds --target full; same content as the stage above.
FROM uvm AS full