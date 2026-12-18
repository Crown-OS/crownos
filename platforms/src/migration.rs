use anyhow::{Context, Result, ensure};
use std::fs;
use std::io::ErrorKind;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt, symlink};
use std::path::{Path, PathBuf};

const BUILD_FILES: [&str; 5] = [
    "profile.json",
    "cargo.toml",
    "makepkg.conf",
    "crown-zstd",
    "desktop.list",
];

pub struct Bundle {
    files: Vec<(PathBuf, Vec<u8>)>,
    defaults: Vec<PathBuf>,
}

fn existing(path: &Path) -> Result<bool> {
    match path.symlink_metadata() {
        Ok(_) => Ok(true),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(false),
        Err(error) => Err(error.into()),
    }
}

fn require_directory(path: &Path) -> Result<()> {
    ensure!(
        path.symlink_metadata()?.is_dir(),
        "expected a directory at {}",
        path.display()
    );
    Ok(())
}

impl Bundle {
    pub fn load(source: &Path) -> Result<Self> {
        let mut defaults = Vec::new();
        for entry in fs::read_dir(source.join("defaults"))? {
            let path = entry?.path();
            ensure!(
                path.extension().is_some_and(|ext| ext == "ron"),
                "unexpected settings file"
            );
            defaults.push(PathBuf::from(
                path.file_name().context("invalid file name")?,
            ));
        }
        ensure!(!defaults.is_empty(), "missing CrownOS defaults");
        defaults.sort();
        let mut files = Vec::new();
        for name in BUILD_FILES
            .map(PathBuf::from)
            .into_iter()
            .chain(defaults.iter().map(|name| Path::new("defaults").join(name)))
        {
            let path = source.join(&name);
            ensure!(
                path.symlink_metadata()?.is_file(),
                "invalid file {}",
                path.display()
            );
            files.push((name, fs::read(path)?));
        }
        Ok(Self { files, defaults })
    }

    pub fn plan_defaults(&self, config: &Path) -> Result<()> {
        for name in &self.defaults {
            let path = config.join(name);
            let action = if existing(&path)? { "Keep" } else { "Link" };
            println!("{action} {}", path.display());
        }
        Ok(())
    }

    fn verify_installed(&self, destination: &Path) -> Result<()> {
        require_directory(destination)?;
        require_directory(&destination.join("defaults"))?;
        ensure!(
            fs::read_dir(destination)?.count() == BUILD_FILES.len() + 1
                && fs::read_dir(destination.join("defaults"))?.count() == self.defaults.len(),
            "profile contents changed, preserve your files before proceeding"
        );
        for (name, bytes) in &self.files {
            let path = destination.join(name);
            ensure!(
                path.symlink_metadata()?.is_file() && &fs::read(&path)? == bytes,
                "file changed, keeping {}",
                path.display()
            );
        }
        Ok(())
    }

    fn install_profile(&self, destination: &Path) -> Result<()> {
        if existing(destination)? {
            return self.verify_installed(destination);
        }
        let stage = destination.with_extension(format!("tmp-{}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&stage)?;
        let install = || -> Result<()> {
            fs::create_dir(stage.join("defaults"))?;
            for (name, bytes) in &self.files {
                fs::write(stage.join(name), bytes)?;
            }
            fs::set_permissions(stage.join("crown-zstd"), fs::Permissions::from_mode(0o755))?;
            fs::rename(&stage, destination)?;
            Ok(())
        };
        if let Err(error) = install() {
            let _ = fs::remove_dir_all(stage);
            return Err(error);
        }
        Ok(())
    }

    pub fn apply(&self, destination: &Path, config: &Path, defaults: bool) -> Result<()> {
        fs::create_dir_all(config)?;
        require_directory(config)?;
        let parent = config.join("profiles");
        fs::create_dir_all(&parent)?;
        require_directory(&parent)?;
        self.install_profile(destination)?;
        if defaults {
            for name in &self.defaults {
                let link = config.join(name);
                if let Err(error) = symlink(destination.join("defaults").join(name), &link)
                    && error.kind() != ErrorKind::AlreadyExists
                {
                    return Err(error).with_context(|| {
                        format!("cannot link {}, run rollback to undo", link.display())
                    });
                }
            }
        }
        Ok(())
    }

    pub fn rollback(&self, destination: &Path, config: &Path) -> Result<()> {
        if !existing(destination)? {
            println!("Profile is absent.");
            return Ok(());
        }
        require_directory(config)?;
        require_directory(&config.join("profiles"))?;
        self.verify_installed(destination)?;
        for name in &self.defaults {
            let link = config.join(name);
            if fs::read_link(&link)
                .is_ok_and(|target| target == destination.join("defaults").join(name))
            {
                fs::remove_file(link)?;
            }
        }
        for (name, _) in &self.files {
            fs::remove_file(destination.join(name))?;
        }
        fs::remove_dir(destination.join("defaults"))?;
        fs::remove_dir(destination)?;
        println!("Removed the CrownOS profile and its settings links.");
        Ok(())
    }
}
