// -----------------------------------------------------------------------------
// ucie2_pipe7_bridge — UCIe 2.0 (FDI) <-> PCIe PIPE 7.1 MAC-facing bridge
// (integrated top, PLAN Item 9).
//
//   FDI TX flit --> ucie2_fdi_ingress --> tx CDC (lclk->pclk) --> TX adapter
//               --> pipe7_mac_datapath_ra (Gen5 128b/130b gearbox / Gen6 raw,
//                   TxElecIdle-gated) --> TxData
//   RxData --> pipe7_mac_datapath_ra --> pipe7_rx_burst_fifo --> rx CDC
//          (pclk->lclk) --> ucie2_fdi_egress --> FDI RX flit
//   FDI link state: ucie2_fdi_link_fsm (gates data on FDI_ACTIVE).
//   PIPE control:   pipe7_mac_ctrl_fsm sequences PowerDown/Rate/Width on PhyStatus.
//   Message bus:    pipe7_msgbus_master + pipe7_regfile drive M2P / consume P2M.
//
// Boundary = the FROZEN (Item 0) FDI + PIPE 7.1 signal set, PLUS a documented
// controller-side MANAGEMENT interface (control req + msgbus req) and bridge
// STATUS outputs — these are the bridge's own management/observability ports, not
// PIPE/FDI spec signals. (No TxDataK: SerDes embeds the sync header in TxData —
// crosscheck E.)
// -----------------------------------------------------------------------------
`default_nettype none

module ucie2_pipe7_bridge
  import ucie2_pipe7_pkg::*;
#(
  parameter int unsigned FDI_W = FDI_DW,             // FDI transfer width (128)
  parameter int unsigned PW    = PIPE_WIDTH_DEFAULT  // active PIPE parallel width
) (
  // ---- Clocks / reset -------------------------------------------------------
  input  wire                    lclk,
  input  wire                    lclk_rst_n,
  input  wire                    pclk,
  input  wire                    pclk_rst_n,

  // ---- FDI: transmit (Protocol Layer -> bridge) -----------------------------
  input  wire [FDI_W-1:0]        lp_data,
  input  wire                    lp_valid,
  input  wire                    lp_irdy,
  input  wire                    lp_is_os,      // flit-type (1=ordered-set, 0=data)
  output wire                    pl_trdy,

  // ---- FDI: receive (bridge -> Protocol Layer) ------------------------------
  output wire [FDI_W-1:0]        pl_data,
  output wire                    pl_valid,
  output wire                    pl_is_os,      // recovered flit-type, valid w/ pl_valid
  output wire                    pl_flit_cancel,

  // ---- FDI: link state machine ----------------------------------------------
  input  wire [3:0]              lp_state_req,
  output wire [3:0]              pl_state_sts,
  input  wire                    lp_linkerror,
  output wire                    pl_stallreq,
  input  wire                    lp_stallack,

  // ---- FDI: rx-active / clock / wake handshakes -----------------------------
  input  wire                    lp_rx_active_req,
  output wire                    pl_rx_active_sts,
  output wire                    pl_clk_req,
  input  wire                    lp_clk_ack,
  input  wire                    lp_wake_req,
  output wire                    pl_wake_ack,

  // ---- Management: PIPE control request (controller -> bridge) --------------
  input  wire                    req_valid,
  input  wire [1:0]              req_kind,        // ctrl_req_e
  input  wire [3:0]              req_power_down,
  input  wire [3:0]              req_rate,
  input  wire [2:0]              req_width,
  input  wire [2:0]              req_rxwidth,
  output wire                    busy,
  output wire                    done,
  output wire                    req_error,

  // ---- Management: message-bus request (controller -> bridge) ---------------
  input  wire                    mb_req_valid,
  input  wire                    mb_req_write,
  input  wire                    mb_req_committed,
  input  wire [MB_ADDR_WIDTH-1:0] mb_req_addr,
  input  wire [MB_DATA_WIDTH-1:0] mb_req_wdata,
  output wire                    mb_req_ready,
  output wire                    mb_busy,
  output wire                    mb_rsp_valid,
  output wire                    mb_rsp_is_read,
  output wire [MB_DATA_WIDTH-1:0] mb_rsp_rdata,
  output wire                    mb_rsp_error,

  // ---- PIPE 7.1: MAC -> PHY (command; MAC-owned) -----------------------------
  output wire [PW-1:0]           tx_data,
  output wire                    tx_data_valid,
  output wire [3:0]              rate,           // rate_e
  output wire [3:0]              power_down,     // powerdown_e
  output wire [2:0]              width,          // width_e (Tx)
  output wire [2:0]              rx_width,       // width_e (Rx)
  output wire                    tx_detect_rx,
  output wire [3:0]              tx_elec_idle,

  // ---- PIPE 7.1: PHY -> MAC (status; PHY-owned) ------------------------------
  input  wire [PW-1:0]           rx_data,
  input  wire                    rx_valid,
  input  wire                    phy_status,
  input  wire [2:0]              rx_status,
  input  wire                    rx_elec_idle,

  // ---- PIPE 7.1: message bus (config plane) ---------------------------------
  output wire [MB_BUS_WIDTH-1:0] m2p_message_bus,
  input  wire [MB_BUS_WIDTH-1:0] p2m_message_bus,

  // ---- Bridge status / observability ----------------------------------------
  output wire                    block_locked,
  output wire                    sync_error,
  output wire                    in_data_phase,
  output wire                    rx_overflow
);

  localparam int PWID = BLOCK_PAYLOAD + 1;   // CDC block-payload width {is_os,data128}
  wire both_rst_n = lclk_rst_n & pclk_rst_n; // CDC spans both domains

  assign tx_detect_rx = 1'b0;   // Rx-detect not modeled

  // ================= FDI link state machine (lclk) =================
  wire link_active;
  ucie2_fdi_link_fsm link (
    .clk(lclk), .reset_n(lclk_rst_n),
    .lp_state_req, .pl_state_sts, .lp_linkerror, .pl_stallreq, .lp_stallack,
    .lp_rx_active_req, .pl_rx_active_sts, .pl_clk_req, .lp_clk_ack,
    .lp_wake_req, .pl_wake_ack, .link_active(link_active)
  );

  // ================= PIPE control plane (pclk) =================
  // fsm_tx_elec_idle is wired to a no-connect; the bridge muxes EI from busy+datapath
  // (see tx_elec_idle assignment below).
  /* verilator lint_off UNUSEDSIGNAL */
  wire [3:0] fsm_tx_elec_idle;
  wire       rx_standby_nc, pclk_change_ack_nc;
  /* verilator lint_on UNUSEDSIGNAL */
  pipe7_mac_ctrl_fsm #(.PCLK_IS_PHY_INPUT(1'b0)) ctrl (
    .pclk, .reset_n(pclk_rst_n),
    .req_valid, .req_kind(ctrl_req_e'(req_kind)),
    .req_power_down, .req_rate, .req_width, .req_rxwidth,
    .busy, .done, .req_error,
    .power_down, .rate, .width, .rx_width,
    .tx_elec_idle(fsm_tx_elec_idle), .rx_standby(rx_standby_nc),
    .pclk_change_ack(pclk_change_ack_nc),
    .phy_status, .pclk_change_ok(1'b1)
  );

  // ================= Controller register-access plane (pclk) =================
  // The controller's register-access request (mb_req_*) is routed by ADDRESS:
  //   - management space (REG_MGMT_BASE .. +MGMT_SPACE_SPAN) -> the UCIe-2.0
  //     management/sideband transport (ucie2_mgmt_sideband, Phase I I4);
  //   - everything else -> the PIPE 7.1 M2P/P2M message bus (the MAC<->PHY config
  //     plane, unchanged from before).
  // One outstanding transaction across the shared port (req_ready gates on both
  // planes). The Gen5 round-trip issues no register requests, so the sacred trace
  // is unaffected.
  wire mgmt_space = (mb_req_addr >= REG_MGMT_BASE) &&
                    (mb_req_addr <  REG_MGMT_BASE + MB_ADDR_WIDTH'(MGMT_SPACE_SPAN));

  // ---- PIPE 7.1 message bus (PHY config plane) ----
  wire                     mbus_req_ready, mbus_busy, mbus_rsp_valid;
  wire                     mbus_rsp_is_read, mbus_rsp_error;
  wire [MB_DATA_WIDTH-1:0] mbus_rsp_rdata;
  pipe7_msgbus_master mbus (
    .pclk, .reset_n(pclk_rst_n),
    .req_valid(mb_req_valid && !mgmt_space),
    .req_write(mb_req_write), .req_committed(mb_req_committed),
    .req_addr(mb_req_addr), .req_wdata(mb_req_wdata),
    .req_ready(mbus_req_ready), .busy(mbus_busy),
    .rsp_valid(mbus_rsp_valid), .rsp_is_read(mbus_rsp_is_read), .rsp_rdata(mbus_rsp_rdata),
    .rsp_error(mbus_rsp_error),
    .m2p(m2p_message_bus), .p2m(p2m_message_bus)
  );
  // PHY Tx-control shadow regfile: written-through from PHY-space writes; the
  // datapath reads PAM4RestrictedLevels from it. (Management-space writes are
  // steered away by !mgmt_space and never disturb this window.)
  wire mb_wr = mb_req_valid && mb_req_ready && mb_req_write && !mgmt_space;
  /* verilator lint_off UNUSEDSIGNAL */
  wire [MB_DATA_WIDTH-1:0]   rf_rdata_nc;
  wire                       rf_hit_nc;
  wire [8*MB_DATA_WIDTH-1:0] rf_snap;
  /* verilator lint_on UNUSEDSIGNAL */
  pipe7_regfile #(.NUM_REGS(8), .BASE_ADDR(REG_PHY_TX_CTRL_BASE)) rf (
    .pclk, .reset_n(pclk_rst_n),
    .host_we(mb_wr), .host_re(1'b0), .host_addr(mb_req_addr), .host_wdata(mb_req_wdata),
    .host_rdata(rf_rdata_nc), .host_hit(rf_hit_nc), .regs_flat(rf_snap)
  );

  // ---- UCIe 2.0 management/sideband transport + management regfile (Phase I I4) ----
  wire                     mgmt_req_ready, mgmt_busy, mgmt_rsp_valid;
  wire                     mgmt_rsp_is_read, mgmt_rsp_error;
  wire [MB_DATA_WIDTH-1:0] mgmt_rsp_rdata;
  wire                     mgmt_rf_we, mgmt_rf_re, mgmt_rf_hit;
  wire [MB_ADDR_WIDTH-1:0] mgmt_rf_addr;
  wire [MB_DATA_WIDTH-1:0] mgmt_rf_wdata, mgmt_rf_rdata;
  /* verilator lint_off UNUSEDSIGNAL */
  wire [MB_BUS_WIDTH-1:0]                 sb_m2c_nc, sb_c2m_nc;   // sideband taps (waves)
  wire [NUM_MGMT_REGS*MB_DATA_WIDTH-1:0]  mgmt_rf_snap;
  /* verilator lint_on UNUSEDSIGNAL */
  ucie2_mgmt_sideband mgmt (
    .pclk, .reset_n(pclk_rst_n),
    .req_valid(mb_req_valid && mgmt_space),
    .req_write(mb_req_write), .req_addr(mb_req_addr), .req_wdata(mb_req_wdata),
    .req_ready(mgmt_req_ready), .busy(mgmt_busy),
    .rsp_valid(mgmt_rsp_valid), .rsp_is_read(mgmt_rsp_is_read),
    .rsp_rdata(mgmt_rsp_rdata), .rsp_error(mgmt_rsp_error),
    .rf_we(mgmt_rf_we), .rf_re(mgmt_rf_re), .rf_addr(mgmt_rf_addr),
    .rf_wdata(mgmt_rf_wdata), .rf_rdata(mgmt_rf_rdata), .rf_hit(mgmt_rf_hit),
    .sb_m2c(sb_m2c_nc), .sb_c2m(sb_c2m_nc)
  );
  pipe7_regfile #(.NUM_REGS(NUM_MGMT_REGS), .BASE_ADDR(REG_MGMT_BASE)) mgmt_rf (
    .pclk, .reset_n(pclk_rst_n),
    .host_we(mgmt_rf_we), .host_re(mgmt_rf_re), .host_addr(mgmt_rf_addr),
    .host_wdata(mgmt_rf_wdata),
    .host_rdata(mgmt_rf_rdata), .host_hit(mgmt_rf_hit), .regs_flat(mgmt_rf_snap)
  );

  // ---- Shared register-access response mux (one outstanding txn at a time) ----
  assign mb_req_ready   = mbus_req_ready & mgmt_req_ready;   // accept only when both planes idle
  assign mb_busy        = mbus_busy | mgmt_busy;
  assign mb_rsp_valid   = mbus_rsp_valid | mgmt_rsp_valid;
  assign mb_rsp_is_read = mgmt_rsp_valid ? mgmt_rsp_is_read : mbus_rsp_is_read;
  assign mb_rsp_rdata   = mgmt_rsp_valid ? mgmt_rsp_rdata   : mbus_rsp_rdata;
  assign mb_rsp_error   = mgmt_rsp_valid ? mgmt_rsp_error   : mbus_rsp_error;
  localparam int PAM4_IDX = int'(REG_PHY_PAM4_RESTRICTED_LEVELS) - int'(REG_PHY_TX_CTRL_BASE);
  wire [MB_DATA_WIDTH-1:0] pam4_levels = rf_snap[PAM4_IDX*MB_DATA_WIDTH +: MB_DATA_WIDTH];

  // ================= TX: FDI ingress -> CDC -> datapath =================
  wire                     ig_blk_valid, ig_blk_is_os, ig_blk_ready;
  wire [BLOCK_PAYLOAD-1:0] ig_blk_data;
  ucie2_fdi_ingress ingress (
    .lp_data, .lp_valid, .lp_irdy, .lp_is_os, .pl_trdy, .link_active,
    .blk_valid(ig_blk_valid), .blk_data(ig_blk_data), .blk_is_os(ig_blk_is_os),
    .blk_ready(ig_blk_ready)
  );

  wire            txc_rd_valid, txc_rd_ready, txc_wr_full;
  wire [PWID-1:0] txc_rd_data;
  /* verilator lint_off UNUSEDSIGNAL */
  wire            txc_rd_error, txc_wr_ready_nc;
  /* verilator lint_on UNUSEDSIGNAL */
  assign ig_blk_ready = !txc_wr_full;

  pipe7_cdc_elastic_buf #(.INPUT_DATA_WIDTH(PWID), .OUTPUT_DATA_WIDTH(PWID), .BUFFER_DEPTH(BUFFER_DEPTH)) tx_cdc (
    .wr_clk(lclk), .rd_clk(pclk), .rst_n(both_rst_n),
    .wr_valid(ig_blk_valid && ig_blk_ready), .wr_ready(txc_wr_ready_nc),
    .wr_data({ig_blk_is_os, ig_blk_data}), .wr_error(1'b0), .wr_full(txc_wr_full),
    .rd_valid(txc_rd_valid), .rd_ready(txc_rd_ready), .rd_data(txc_rd_data), .rd_error(txc_rd_error)
  );

  // TX adapter: 1-block/PCLK CDC drives the gearbox burst-accept interface.
  wire        data_enable = txc_rd_valid;
  wire [1:0]  g5_pl_acc;
  wire [1:0]  g5_pl_cnt = txc_rd_valid ? 2'd1 : 2'd0;
  // TX CDC read: the Gen5 gearbox drains via its framer accept; the Gen6 raw path
  // (I6) drains one block/PCLK when its datapath accepts. Muxed by rate so the
  // Gen5 default is byte-identical (tx_is_gen6 is 0 -> |g5_pl_acc, unchanged).
  wire        tx_is_gen6 = (rate == RATE_GEN6);
  wire        g6_pl_ready;
  assign txc_rd_ready = tx_is_gen6 ? (txc_rd_valid & g6_pl_ready) : |g5_pl_acc;

  wire [1:0]               g5_rx_cnt;
  wire [BLOCK_PAYLOAD-1:0] g5_rx_data0, g5_rx_data1;
  wire                     g5_rx_os0, g5_rx_os1;
  wire                     g6_rx_valid;
  wire [PW-1:0]            g6_rx_data;
  /* verilator lint_off UNUSEDSIGNAL */
  wire [MB_DATA_WIDTH-1:0] pam4_cfg_nc;
  /* verilator lint_on UNUSEDSIGNAL */

  wire [3:0] dp_tx_elec_idle;
  // TxElecIdle ownership: the datapath controls EI in the steady state.
  // When the control FSM is busy (PowerDown/Rate/Width transition in flight) EI
  // must be asserted regardless of the datapath phase.  Mux here so the FSM
  // does not need a dedicated prep-state for PowerDown (busy already holds EI
  // high for the full duration of every in-flight request, satisfying PIPE 7.1
  // §8.4.1 for both Rate/Width and PowerDown transitions).
  assign tx_elec_idle = busy ? 4'hF : dp_tx_elec_idle;

  pipe7_mac_datapath_ra #(.PIPE_WIDTH(PW)) datapath (
    .clk(pclk), .reset_n(pclk_rst_n),
    .rate, .power_down, .data_enable, .pam4_restricted_levels(pam4_levels),
    .g5_pl_cnt, .g5_pl_data0(txc_rd_data[BLOCK_PAYLOAD-1:0]), .g5_pl_is_os0(txc_rd_data[BLOCK_PAYLOAD]),
    .g5_pl_data1('0), .g5_pl_is_os1(1'b0), .g5_pl_acc,
    .g6_pl_valid(txc_rd_valid), .g6_pl_data(PW'(txc_rd_data[BLOCK_PAYLOAD-1:0])), .g6_pl_ready(g6_pl_ready),
    .tx_data, .tx_data_valid, .tx_elec_idle(dp_tx_elec_idle),
    .rx_data, .rx_valid, .rx_elec_idle,
    .g5_rx_cnt, .g5_rx_data0, .g5_rx_os0, .g5_rx_data1, .g5_rx_os1,
    .g6_rx_valid, .g6_rx_data,
    .block_locked, .sync_error, .in_data_phase, .pam4_cfg_out(pam4_cfg_nc)
  );

  // ================= RX: burst FIFO -> CDC -> FDI egress =================
  wire                     rx_is_gen6 = (rate == RATE_GEN6);
  wire [BLOCK_PAYLOAD-1:0] g6_rx_blk;
  generate
    if (PW >= BLOCK_PAYLOAD) begin : g_g6_trunc
      assign g6_rx_blk = g6_rx_data[BLOCK_PAYLOAD-1:0];
    end else begin : g_g6_pad
      assign g6_rx_blk = {{(BLOCK_PAYLOAD-PW){1'b0}}, g6_rx_data};
    end
  endgenerate

  wire [1:0]      rx_push_cnt = rx_is_gen6 ? {1'b0, g6_rx_valid} : g5_rx_cnt;
  wire [PWID-1:0] rx_din0     = rx_is_gen6 ? {1'b0, g6_rx_blk} : {g5_rx_os0, g5_rx_data0};
  wire [PWID-1:0] rx_din1     = {g5_rx_os1, g5_rx_data1};

  wire            rxb_valid, rxb_overflow;
  wire [PWID-1:0] rxb_data;
  wire            rxc_rd_valid, rxc_rd_ready, rxc_wr_ready;
  wire [PWID-1:0] rxc_rd_data;
  /* verilator lint_off UNUSEDSIGNAL */
  wire            rxc_wr_full;
  /* verilator lint_on UNUSEDSIGNAL */
  wire            rxc_rd_error;   // per-block RX error carried by the CDC (I3)

  pipe7_rx_burst_fifo #(.WIDTH(PWID), .DEPTH(4)) rx_burst (
    .clk(pclk), .reset_n(pclk_rst_n),
    .push_cnt(rx_push_cnt), .din0(rx_din0), .din1(rx_din1),
    .pop_valid(rxb_valid), .pop_data(rxb_data), .pop_ready(rxc_wr_ready),
    .overflow(rxb_overflow)
  );

  // rx_overflow: sticky error flag — set on any burst overflow, cleared only by
  // reset.  A future management soft-clear write will be wired here once the
  // regfile interface is complete.
  logic rx_overflow_q;
  always_ff @(posedge pclk or negedge pclk_rst_n) begin
    if (!pclk_rst_n)      rx_overflow_q <= 1'b0;
    else if (rxb_overflow) rx_overflow_q <= 1'b1;
  end
  assign rx_overflow = rx_overflow_q;

  // Tag blocks written to the RX CDC while the RX FIFO has overflowed (I3): the CDC
  // carries this per-block error to the read (lclk) side as rxc_rd_error, which the
  // egress turns into pl_flit_cancel to retract the untrustworthy flit.
  pipe7_cdc_elastic_buf #(.INPUT_DATA_WIDTH(PWID), .OUTPUT_DATA_WIDTH(PWID), .BUFFER_DEPTH(BUFFER_DEPTH)) rx_cdc (
    .wr_clk(pclk), .rd_clk(lclk), .rst_n(both_rst_n),
    .wr_valid(rxb_valid), .wr_ready(rxc_wr_ready),
    .wr_data(rxb_data), .wr_error(rx_overflow_q), .wr_full(rxc_wr_full),
    .rd_valid(rxc_rd_valid), .rd_ready(rxc_rd_ready), .rd_data(rxc_rd_data), .rd_error(rxc_rd_error)
  );

  ucie2_fdi_egress egress (
    .blk_valid(rxc_rd_valid), .blk_data(rxc_rd_data[BLOCK_PAYLOAD-1:0]),
    .blk_is_os(rxc_rd_data[BLOCK_PAYLOAD]), .blk_err(rxc_rd_error),
    .blk_ready(rxc_rd_ready), .link_active(link_active),
    .pl_data, .pl_valid, .pl_is_os, .pl_flit_cancel
  );

  // Intentionally unused: PIPE RxStatus (handling is future work). RxElecIdle now drives the
  // Gen5 deframer's end-of-burst residue discard (datapath `rx_elec_idle`).
  // The recovered block's is_os bit is now forwarded to FDI RX via pl_is_os (I2).
  /* verilator lint_off UNUSEDSIGNAL */
  wire _unused = (|rx_status);
  /* verilator lint_on UNUSEDSIGNAL */

endmodule : ucie2_pipe7_bridge

`default_nettype wire
