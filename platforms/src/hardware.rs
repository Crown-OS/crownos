use crate::Profile;
use anyhow::{Context, Result};
use std::{env, fs};

pub fn compatible(profile: &Profile) -> Result<bool> {
    if env::consts::ARCH != profile.arch {
        return Ok(false);
    }
    match profile.platform.as_str() {
        "x86" if profile.arch == "x86_64" => {
            if profile.name == "x86-64" {
                return Ok(true);
            }
            let info = fs::read_to_string("/proc/cpuinfo")?;
            let cores: Vec<_> = info
                .split("\n\n")
                .filter(|core| !core.trim().is_empty())
                .collect();
            Ok(!cores.is_empty() && cores.iter().all(|core| x86(&profile.name, core)))
        }
        "mac" | "snapdragon" if profile.arch == "aarch64" => {
            let devices = fs::read("/sys/firmware/devicetree/base/compatible")
                .or_else(|_| fs::read("/proc/device-tree/compatible"))
                .context("cannot identify this ARM board from its device tree")?;
            Ok(device_matches(&profile.device_tree, &devices))
        }
        _ => Ok(false),
    }
}

fn device_matches(patterns: &[String], devices: &[u8]) -> bool {
    devices.split(|&byte| byte == 0).any(|device| {
        patterns
            .iter()
            .any(|pattern| match pattern.strip_suffix('*') {
                Some(prefix) => device.starts_with(prefix.as_bytes()),
                None => device == pattern.as_bytes(),
            })
    })
}

fn zen_generation(family: u32, model: u32) -> Option<u8> {
    match (family, model) {
        (0x17, 0x00..=0x2f) => Some(1),
        (0x17, 0x30..=0x3f | 0x47 | 0x60..=0x7f | 0x84..=0xaf) => Some(2),
        (0x19, 0x00..=0x0f | 0x20..=0x5f) => Some(3),
        (0x19, 0x10..=0x1f | 0x60..=0x7f | 0xa0..=0xaf) => Some(4),
        (0x1a, 0x00..=0x7f) => Some(5),
        _ => None,
    }
}

fn x86(name: &str, core: &str) -> bool {
    let value = |key| {
        core.lines()
            .filter_map(|line| line.split_once(':'))
            .find(|(field, _)| field.trim() == key)
            .map(|(_, data)| data.trim())
    };
    let flags: Vec<_> = value("flags")
        .unwrap_or_default()
        .split_whitespace()
        .collect();
    let has = |required: &str| {
        required
            .split_whitespace()
            .all(|flag| flags.contains(&flag))
    };
    let v2 = has("cx16 lahf_lm popcnt pni ssse3 sse4_1 sse4_2");
    let v3 = v2 && has("avx avx2 bmi1 bmi2 f16c fma movbe xsave") && (has("abm") || has("lzcnt"));
    let v4 = v3 && has("avx512f avx512bw avx512cd avx512dq avx512vl");
    match name {
        "x86-64-v2" => v2,
        "x86-64-v3" => v3,
        "x86-64-v4" => v4,
        _ if value("vendor_id") == Some("AuthenticAMD") && v3 => {
            let number = |key| value(key).and_then(|s| s.parse().ok());
            let Some(generation) = number("cpu family")
                .zip(number("model"))
                .and_then(|(family, model)| zen_generation(family, model))
            else {
                return false;
            };
            name == format!("znver{generation}")
                && has("aes pclmulqdq sha_ni adx rdseed sse4a")
                && (generation < 2 || has("clwb rdpid"))
                && (generation < 3 || has("vaes vpclmulqdq"))
                && (generation < 4 || (v4 && has("avx512_bf16 avx512_vnni avx512vbmi")))
                && (generation < 5 || has("avx512_vp2intersect avx_vnni"))
        }
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_exact_device_tree_entries() {
        let mac = vec!["apple,t8103".into()];
        let board = b"apple,j274\0apple,t8103\0";
        assert!(device_matches(&mac, board));
        assert!(!device_matches(&mac, b"apple,t81030\0"));
        assert!(!device_matches(&["qcom,*".into()], board));
        assert!(device_matches(
            &["qcom,x1e80100".into()],
            b"qcom,x1e80100\0"
        ));
    }

    #[test]
    fn rejects_incomplete_or_ambiguous_cpu_data() {
        let info = "vendor_id: AuthenticAMD\ncpu family: 25\nmodel: 1\nflags: cx16 lahf_lm popcnt pni ssse3 sse4_1 sse4_2 avx avx2 bmi1 bmi2 f16c fma movbe xsave abm aes pclmulqdq sha_ni adx rdseed sse4a clwb rdpid vaes vpclmulqdq";
        assert!(x86("znver3", info));
        assert!(x86("x86-64-v3", info));
        assert!(!x86("x86-64-v4", info));
        assert!(!x86("znver3", &info.replace("avx2", "")));
        assert!(!x86(
            "znver3",
            &info.replace("AuthenticAMD", "GenuineIntel")
        ));
        assert!(!x86("znver4", info));
        assert_eq!(zen_generation(23, 1), Some(1));
        assert_eq!(zen_generation(23, 49), Some(2));
        assert_eq!(zen_generation(25, 97), Some(4));
        assert_eq!(zen_generation(26, 68), Some(5));
        assert_eq!(zen_generation(27, 0), None);
        let zen5 = format!(
            "{} avx512f avx512bw avx512cd avx512dq avx512vl avx512_bf16 avx512_vnni avx512vbmi avx512_vp2intersect avx_vnni",
            info.replace("family: 25", "family: 26")
        );
        assert!(x86("znver5", &zen5));
    }
}
