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
  ]
]

def patch(source):
    for old,new in REPLACEMENTS:
        if source.count(old)!=1:
            raise ValueError("Pinned source anchor missing or non-unique: "+old[:80])
        source=source.replace(old,new,1)
    return source

if __name__=="__main__":
    path=Path(sys.argv[1])
    path.write_text(patch(path.read_text(encoding="utf-8")),encoding="utf-8")
