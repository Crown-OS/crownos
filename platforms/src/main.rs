mod hardware;
mod migration;

use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use std::{env, fs, path::PathBuf};

#[derive(Deserialize)]
struct Profile {
    name: String,
    platform: String,
    arch: String,
    baseline: String,
    flags: String,
    #[serde(default)]
    device_tree: Vec<String>,
}

fn config_dir() -> Result<PathBuf> {
    let root = env::var_os("XDG_CONFIG_HOME")
        .filter(|path| !path.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".config")))
        .context("set HOME or XDG_CONFIG_HOME")?;
    ensure!(root.is_absolute(), "use an absolute config path");
    Ok(root.join("crownos"))
}

fn main() -> Result<()> {
    let mut args = env::args().skip(1);
    let action = args.next().unwrap_or_else(|| "plan".to_string());
    let defaults = match args.next().as_deref() {
        None => false,
        Some("--defaults") if matches!(action.as_str(), "plan" | "apply") => true,
        _ => bail!("use crown-migrate --help"),
    };
    ensure!(args.next().is_none(), "too many arguments");
    match action.as_str() {
        "--help" | "-h" => {
            println!("crown-migrate [plan|apply] [--defaults]\ncrown-migrate rollback");
            println!(
                "Plan is read-only. Apply installs an opt-in build profile.\n--defaults links missing desktop settings. Rollback preserves local edits."
            );
            return Ok(());
        }
        "plan" | "apply" | "rollback" => (),
        _ => bail!("unknown command, use crown-migrate --help"),
    }

    let source = env::current_exe()?.with_file_name("profile");
    let profile: Profile = serde_json::from_slice(
        &fs::read(source.join("profile.json"))
            .context("keep crown-migrate and the profile directory together")?,
    )?;
    ensure!(
        !profile.name.is_empty()
            && profile
                .name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-'),
        "invalid profile name"
    );
    let config = config_dir()?;
    let destination = config.join("profiles").join(&profile.name);
    println!(
        "CrownOS {} on {}\n{}\nProfile directory: {}",
        profile.name,
        profile.arch,
        profile.flags,
        destination.display()
    );
    let files = migration::Bundle::load(&source)?;
    if action == "rollback" {
        return files.rollback(&destination, &config);
    }
    let supported = match hardware::compatible(&profile) {
        Ok(matches) => matches,
        Err(error) => {
            eprintln!("Hardware check: {error:#}");
            false
        }
    };
    println!("Hardware match: {supported}");
    if !supported {
        println!(
            "Check the platform and CPU. The baseline for this platform is {}.",
            profile.baseline
        );
    }
    if defaults {
        files.plan_defaults(&config)?;
    }
    if action == "plan" {
        println!("No changes made. Use apply to install the build profile.");
        return Ok(());
    }
    ensure!(supported, "cannot confirm hardware compatibility");
    files.apply(&destination, &config, defaults)?;
    println!(
        "Profile ready. Use cargo --config \"{0}/cargo.toml\" build --release or makepkg --config \"{0}/makepkg.conf\".",
        destination.display()
    );
    Ok(())
}
