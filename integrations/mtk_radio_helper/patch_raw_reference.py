"""Source overlay for the pinned GPL-2.0-only NekoDrop radio reference.

Compile only. No installation, process launch or driver access.
"""
import sys
from pathlib import Path
REPLACEMENTS = [
  [
    "  bool no_block_ack = false;",
    "  bool no_block_ack = false;\n  bool pugn_raw = false;"
  ],
  [
    "    } else if (a == \"--no-block-ack\") {",
    "    } else if (a == \"--pugn-ldn-raw\") {\n      pugn_raw = true;\n    } else if (a == \"--no-block-ack\") {"
  ],
  [
    "  if (channel <= 14) width = 20;",
    "  if (pugn_raw) {\n    // Isolated reference only: no concurrent station, no AWDL aggregation.\n    if (probe_only || reset_only || boot_test || he80 || !sta_config_path.empty() ||\n        channel < 1 || channel > 11 || width != 20 || run_for == 0 || run_for > 300 ||\n        dev_opts.country != \"US\") {\n      log_line(\"PugN raw reference requires US 2.4GHz/20MHz, finite lease, no station or other mode\");\n      return 2;\n    }\n    no_block_ack = true;\n  }\n  if (channel <= 14) width = 20;"
  ],
  [
    "  PipeServer pipe(RADIO_LINK_PIPE_NAME, stopping, 1u << 19);",
    "  PipeServer pipe(pugn_raw ? R\"(\\\\.\\pipe\\pugn-mtk-ldn-reference)\" : RADIO_LINK_PIPE_NAME, stopping, 1u << 19);"
  ],
  [
    "{pipe.shm_cap_flag(), 0}};",
    "{static_cast<uint8_t>(pugn_raw ? 0 : pipe.shm_cap_flag()),\n                              static_cast<uint8_t>(pugn_raw ? 0x4c : 0)}};"
  ],
  [
    "        if (hdr.length > RADIO_LINK_MAX_PAYLOAD) break;",
    "        if (hdr.length > RADIO_LINK_MAX_PAYLOAD) break;\n        if (pugn_raw && (hdr.reserved != 0 ||\n            !((hdr.type == RADIO_LINK_TX && hdr.length >= 32) ||\n              (hdr.type == RADIO_LINK_SET_CHANNEL && hdr.length == 1) ||\n              (hdr.type == RADIO_LINK_SET_ADDRESS && hdr.length == 6)))) break;"
  ],
  [
    "        const uint8_t ch = c.payload[0];\n        if (ch != awdl_channel) {",
    "        const uint8_t ch = c.payload[0];\n        if (pugn_raw && (ch < 1 || ch > 11)) { g_quit_requested = true; break; }\n        if (ch != awdl_channel) {"
  ],
  [
    "        dev.kick_tx();\n        std::memcpy(own_mac.data(), c.payload.data(), 6);",
    "        if (pugn_raw && ((c.payload[0] & 3u) != 2u)) { g_quit_requested = true; break; }\n        dev.kick_tx();\n        std::memcpy(own_mac.data(), c.payload.data(), 6);"
  ],
  [
    "          const bool is_data = (frame[0] & 0x0cu) == 0x08u;",
    "          if (pugn_raw) {\n            // Pass the submitted MPDU to the driver without AWDL QoS/BA/AMSDU transformations.\n            // The lower-level hardware TX behavior still requires independent validation.\n            if (flen < 24 || (frame[0] & 0x0cu) == 0x04u ||\n                std::memcmp(frame + 10, own_mac.data(), 6) != 0) {\n              g_quit_requested = true; break;\n            }\n            if (!dev.transmit(frame, flen, tx_params, false)) break;\n            tx_sent++;\n            awdl_tx_q.pop_front();\n            continue;\n          }\n          const bool is_data = (frame[0] & 0x0cu) == 0x08u;"
  ],
  [
    "      const uint64_t heard = now_us();",
    "      if (pugn_raw) {\n        // Do not interpret or rewrite AWDL frames in this reference mode.\n        if (pipe.connected() && f.len >= 24 && f.channel == awdl_channel &&\n            sizeof(MinimalRadiotap) + f.len <= RADIO_LINK_MAX_PAYLOAD)\n          append_rx_wire(f, rx_batch);\n        return;\n      }\n      const uint64_t heard = now_us();"
  ],
  [
    "constexpr uint16_t kBackgroundScan = 0x103; /* \"scan-bg [SSID hex]\" on stdin */",
    "constexpr uint16_t kBackgroundScan = 0x103; /* \"scan-bg [SSID hex]\" on stdin */\nconstexpr auto kPugnChannelResult = static_cast<radio_link_type>(0x104); // Raw reference only, driver-reported result."
  ],
  [
    "      pipe.drop_client();\n    }\n  });",
    "      if (pugn_raw) g_quit_requested = true;\n      pipe.drop_client();\n      if (pugn_raw) break; // Never reuse raw session state across clients.\n    }\n  });"
  ],
  [
    "  std::deque<PendingCmd> awdl_tx_q;",
    "  std::deque<PendingCmd> awdl_tx_q;\n  bool pugn_tx_seen = false;"
  ],
  [
    "        const uint8_t ch = c.payload[0];\n        if (pugn_raw && (ch < 1 || ch > 11)) { g_quit_requested = true; break; }\n        if (ch != awdl_channel) {",
    "        const uint8_t ch = c.payload[0];\n        if (pugn_raw) {\n          // This compile-only reference allows retune before TX only. A\n          // drained software queue does not establish hardware DMA completion.\n          if (ch < 1 || ch > 11 || pugn_tx_seen || !awdl_tx_q.empty()) {\n            g_quit_requested = true; break;\n          }\n          dev.kick_tx();\n          const bool ok = dev.set_channel(ch, 20) && dev.channel() == ch && dev.width_mhz() == 20;\n          const uint8_t result[] = {ch, static_cast<uint8_t>(dev.channel()),\n              static_cast<uint8_t>(dev.width_mhz()), static_cast<uint8_t>(ok ? 1 : 0)};\n          pipe.send(kPugnChannelResult, std::span<const uint8_t>(result, sizeof(result)));\n          if (!ok) { g_quit_requested = true; break; }\n          awdl_channel = ch;\n          continue;\n        }\n        if (ch != awdl_channel) {"
  ],
  [
    "            if (!dev.transmit(frame, flen, tx_params, false)) break;\n            tx_sent++;\n            awdl_tx_q.pop_front();",
    "            pugn_tx_seen = true;\n            if (!dev.transmit(frame, flen, tx_params, false)) break;\n            tx_sent++;\n            awdl_tx_q.pop_front();"
  ],
  [
    "        if (pugn_raw && ((c.payload[0] & 3u) != 2u)) { g_quit_requested = true; break; }",
    "        if (pugn_raw && (((c.payload[0] & 3u) != 2u) || pugn_tx_seen || !awdl_tx_q.empty())) { g_quit_requested = true; break; }"
  ],
  [
    "  mtk::MtkDevice dev(log_line);",
    "  mtk::MtkDevice dev(log_line);\n  dev.set_pugn_raw_rx(pugn_raw);"
  ],
  [
    "void append_rx_wire(const mtk::RxFrame &f, std::vector<uint8_t> &batch) {",
    "// Raw reference only: parser has rejected descriptor FCS errors and\n// split frames; upstream RxFrame contract excludes the FCS. This reports\n// that software contract, not independently measured over-air integrity.\nvoid append_pugn_rx_wire(const mtk::RxFrame &f, std::vector<uint8_t> &batch) {\n  const uint16_t freq = channel_to_mhz(f.channel);\n  const uint16_t channel_flags = 0x00a0u;\n  const uint8_t rt[] = {0,0,15,0,0x2a,0,0,0,0,0,\n      static_cast<uint8_t>(freq),static_cast<uint8_t>(freq >> 8),\n      static_cast<uint8_t>(channel_flags),static_cast<uint8_t>(channel_flags >> 8),\n      static_cast<uint8_t>(f.dbm)};\n  const radio_link_header hdr{static_cast<uint16_t>(RADIO_LINK_RX),0,\n      static_cast<uint32_t>(sizeof(rt)+f.len)};\n  const size_t old = batch.size();\n  batch.resize(old+sizeof(hdr)+sizeof(rt)+f.len);\n  uint8_t *dst = batch.data()+old;\n  std::memcpy(dst,&hdr,sizeof(hdr));\n  std::memcpy(dst+sizeof(hdr),rt,sizeof(rt));\n  std::memcpy(dst+sizeof(hdr)+sizeof(rt),f.data,f.len);\n}\n\nvoid append_rx_wire(const mtk::RxFrame &f, std::vector<uint8_t> &batch) {"
  ],
  [
    "            sizeof(MinimalRadiotap) + f.len <= RADIO_LINK_MAX_PAYLOAD)\n          append_rx_wire(f, rx_batch);",
    "            15u + f.len <= RADIO_LINK_MAX_PAYLOAD)\n          append_pugn_rx_wire(f, rx_batch);"
  ],
  [
    "        dev.set_address(own_mac.data());",
    "        if (!dev.set_address(own_mac.data()) && pugn_raw) { g_quit_requested = true; break; }"
  ],
  [
    "constexpr auto kPugnChannelResult = static_cast<radio_link_type>(0x104); // Raw reference only, driver-reported result.",
    "constexpr auto kPugnChannelResult = static_cast<radio_link_type>(0x104); // Raw reference only, driver-reported result.\nconstexpr auto kPugnTxResult = static_cast<radio_link_type>(0x105);"
  ],
  [
    "  uint64_t awdl_tx_acked = 0, awdl_tx_failed = 0;\n  dev.set_tx_status_handler([&](unsigned token, bool acked, unsigned) {",
    "  int pugn_pending_token = -1;\n  uint64_t pugn_tx_deadline = 0;\n  unsigned pugn_tx_count = 0;\n  auto pugn_report_tx = [&](unsigned token, uint8_t phase, bool ok, unsigned tries) {\n    const uint8_t result[] = {static_cast<uint8_t>(token), static_cast<uint8_t>(token >> 8),\n        phase, static_cast<uint8_t>(ok ? 1 : 0), static_cast<uint8_t>(tries), 0};\n    if (!pipe.send(kPugnTxResult, std::span<const uint8_t>(result,sizeof(result))))\n      g_quit_requested = true;\n  };\n  uint64_t awdl_tx_acked = 0, awdl_tx_failed = 0;\n  dev.set_tx_status_handler([&](unsigned token, bool acked, unsigned tries) {\n    if (pugn_raw) {\n      if (pugn_pending_token < 0 || token != static_cast<unsigned>(pugn_pending_token)) {\n        g_quit_requested = true; return;\n      }\n      pugn_report_tx(token, 1, acked, tries);\n      pugn_pending_token = -1;\n      if (!acked) g_quit_requested = true;\n      return;\n    }"
  ],
  [
    "  while (!g_quit_requested) {\n    size_t tx_sent = 0;",
    "  while (!g_quit_requested) {\n    if (pugn_raw && pugn_pending_token >= 0 && now_us() >= pugn_tx_deadline) {\n      log_line(\"PugN raw reference: TX completion timeout; outcome unknown\");\n      break;\n    }\n    size_t tx_sent = 0;"
  ],
  [
    "            pugn_tx_seen = true;\n            if (!dev.transmit(frame, flen, tx_params, false)) break;\n            tx_sent++;\n            awdl_tx_q.pop_front();\n            continue;",
    "            // One unicast at a time, fixed legacy rate, no BA or rate fallback.\n            // TX-free status is not independent RF proof.\n            if (pugn_pending_token >= 0) break;\n            if (pugn_tx_count >= 256 || (frame[4] & 1u) || tx_params.no_ack ||\n                tx_params.is_ht || tx_params.is_vht || tx_params.rate_mbps != 6) {\n              g_quit_requested = true; break;\n            }\n            pugn_tx_seen = true;\n            const int token = dev.transmit_raw(frame, flen, mtk::MtkDevice::tx_rate_ofdm(6));\n            if (token < 0) { g_quit_requested = true; break; }\n            pugn_pending_token = token;\n            pugn_tx_deadline = now_us() + 2000000u;\n            ++pugn_tx_count;\n            pugn_report_tx(static_cast<unsigned>(token), 0, true, 0);\n            tx_sent++;\n            awdl_tx_q.pop_front();\n            break;"
  ],
  [
    "  PipeServer pipe(pugn_raw ? R\"(\\\\.\\pipe\\pugn-mtk-ldn-reference)\" : RADIO_LINK_PIPE_NAME, stopping, 1u << 19);",
    "  PipeServer pipe(pugn_raw ? R\"(\\\\.\\pipe\\pugn-mtk-ldn-reference)\" : RADIO_LINK_PIPE_NAME,\n      [pugn_raw]() { return stopping() || (pugn_raw && g_quit_requested.load()); }, 1u << 19, !pugn_raw);"
  ],
  [
    "    if (cmds.size() < 4096) cmds.push_back(std::move(m));",
    "    if (cmds.size() < 4096) cmds.push_back(std::move(m));\n    else if (pugn_raw) g_quit_requested = true;"
  ],
  [
    "    if (!rx_batch.empty()) pipe.send_raw(rx_batch);",
    "    if (!rx_batch.empty() && !pipe.send_raw(rx_batch) && pugn_raw) g_quit_requested = true;"
  ],
  [
    "          pipe.send(kPugnChannelResult, std::span<const uint8_t>(result, sizeof(result)));",
    "          if (!pipe.send(kPugnChannelResult, std::span<const uint8_t>(result, sizeof(result)))) { g_quit_requested = true; break; }"
  ],
  [
    "  bool pugn_raw = false;",
    "  bool pugn_raw = false;\n  bool pugn_passive = false;"
  ],
  [
    "    } else if (a == \"--pugn-ldn-raw\") {\n      pugn_raw = true;",
    "    } else if (a == \"--pugn-ldn-passive\") {\n      pugn_raw = true;\n      pugn_passive = true;\n    } else if (a == \"--pugn-ldn-raw\") {\n      pugn_raw = true;"
  ],
  [
    "        if (hdr.length > RADIO_LINK_MAX_PAYLOAD) break;",
    "        if (hdr.length > RADIO_LINK_MAX_PAYLOAD) break;\n        if (pugn_passive && hdr.type != RADIO_LINK_SET_CHANNEL) break;"
  ],
  [
    "  std::thread([&push_cmd] {",
    "  std::thread([&push_cmd,pugn_raw] {"
  ],
  [
    "      if (std::strncmp(line, \"rejoin\", 6) == 0) {",
    "      if (pugn_raw) continue; // Raw mode only accepts quit on stdin.\n      if (std::strncmp(line, \"rejoin\", 6) == 0) {"
  ],
  [
    "  }).detach();\n\n  std::thread timer;",
    "    if (pugn_raw) g_quit_requested = true; // Parent stdin EOF requests clean shutdown.\n  }).detach();\n\n  std::thread timer;"
  ],
  [
    "  return channel_restored && reset ? 0 : 1;",
    "  if (pugn_raw && channel_restored && reset) log_line(\"PUGN_RAW_SHUTDOWN_CONFIRMED\");\n  return channel_restored && reset ? 0 : 1;"
  ]
]

DEVICE_HEADER_REPLACEMENTS = [
  [
    "  void set_stop_check(StopCheck fn) { _stopping = std::move(fn); }",
    "  void set_stop_check(StopCheck fn) { _stopping = std::move(fn); }\n  void set_pugn_raw_rx(bool enabled) { _pugn_raw_rx = enabled; }"
  ],
  [
    "  std::vector<uint8_t> _rx_unpad_buf;",
    "  bool _pugn_raw_rx = false;\n  std::vector<uint8_t> _rx_unpad_buf;"
  ]
]
DEVICE_SOURCE_REPLACEMENTS = [
  [
    "  if (rx_ch == 0) rx_ch = _channel;",
    "  if (_pugn_raw_rx && (rx_ch < 1 || rx_ch > 11)) return false;\n  if (rx_ch == 0) rx_ch = _channel;"
  ],
  [
    "  const bool sealed = (frame_ptr[1] & 0x40u) != 0;",
    "  if (_pugn_raw_rx && amsdu_part != 0u) return false;\n  const bool sealed = (frame_ptr[1] & 0x40u) != 0;"
  ],
  [
    "    snoop_rx_ba(f.data, f.len);",
    "    if (!_pugn_raw_rx) snoop_rx_ba(f.data, f.len);"
  ]
]

PIPE_REPLACEMENTS = [
  [
    "DWORD buffer_bytes = kBufferBytes)\n      : _stopping(std::move(stopping)) {",
    "DWORD buffer_bytes = kBufferBytes, bool enable_shm = true)\n      : _stopping(std::move(stopping)), _shm(enable_shm) {"
  ]
]
SHM_REPLACEMENTS = [
  [
    "  RadioShmServer() {",
    "  explicit RadioShmServer(bool enabled = true) {\n    if (!enabled) return;"
  ]
]

def patch(source, replacements=REPLACEMENTS):
    for old,new in replacements:
        if source.count(old)!=1:
            raise ValueError("Pinned source anchor missing or non-unique: "+old[:80])
        source=source.replace(old,new,1)
    return source

if __name__=="__main__":
    path=Path(sys.argv[1])
    for name,replacements in ((path.name,REPLACEMENTS),("mtk_dev.h",DEVICE_HEADER_REPLACEMENTS),("mtk_dev.cpp",DEVICE_SOURCE_REPLACEMENTS)):
        target=path.with_name(name)
        target.write_text(patch(target.read_text(encoding="utf-8"),replacements),encoding="utf-8")
    shared=path.parent.parent.parent/"iwxradio"/"src"
    for name,replacements in (("pipe_server.h",PIPE_REPLACEMENTS),("radio_shm.h",SHM_REPLACEMENTS)):
        target=shared/name
        target.write_text(patch(target.read_text(encoding="utf-8"),replacements),encoding="utf-8")
