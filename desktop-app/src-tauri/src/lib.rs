use std::fs::{create_dir_all, File};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::{Manager, RunEvent, State};
use uuid::Uuid;

/// Holds the running causly-analyst-runtime so we can kill it when the app exits.
/// Without this, closing the window would leave the Python process (and its bound
/// port 8765) running in the background.
struct SidecarState(Mutex<Option<Child>>);

/// Random secret generated for this launch. The sidecar refuses any request that does not
/// carry it (see desktop_runtime/security.py), so other programs and web pages that can
/// reach localhost:8765 cannot use the runtime. The webview asks for it with the
/// `runtime_token` command before it makes its first request.
struct RuntimeToken(String);

#[tauri::command]
fn runtime_token(token: State<'_, RuntimeToken>) -> String {
  token.0.clone()
}

/// Stops the runtime before an update is installed: the installer has to replace the runtime
/// executable, which Windows will not allow while it is running.
#[tauri::command]
fn stop_runtime(state: State<'_, SidecarState>) {
  if let Some(child) = state.0.lock().unwrap().take() {
    stop_sidecar(child);
  }
}

fn new_token() -> String {
  format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple())
}

/// Stop the runtime *and everything it started* (the code-execution workers are its
/// children). On Windows `taskkill /T` takes the whole tree down; the runtime also exits
/// by itself once this app is gone (CAUSLY_PARENT_PID, see desktop_runtime/lifecycle.py),
/// which covers crashes where this code never runs.
fn stop_sidecar(mut child: Child) {
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let _ = Command::new("taskkill")
      .args(["/PID", &child.id().to_string(), "/T", "/F"])
      .creation_flags(CREATE_NO_WINDOW)
      .status();
  }
  let _ = child.kill();
  let _ = child.wait();
}

/// Starts the packaged runtime: the PyInstaller *folder* build that is shipped as the
/// `runtime` resource (a one-file build unpacks itself on every launch, which took
/// 10-30 s). Its output goes to `runtime.log` in the app's log folder.
fn spawn_runtime(app: &tauri::AppHandle, token: String) -> Result<Child, Box<dyn std::error::Error>> {
  let exe_name = if cfg!(windows) { "causly-analyst-runtime.exe" } else { "causly-analyst-runtime" };
  let exe = app.path().resource_dir()?.join("runtime").join(exe_name);

  let log_dir = app.path().app_log_dir()?;
  create_dir_all(&log_dir)?;
  let log = File::create(log_dir.join("runtime.log"))?;

  let mut command = Command::new(&exe);
  command
    .current_dir(exe.parent().unwrap_or(&log_dir))
    .env("CAUSLY_RUNTIME_TOKEN", token)
    // The runtime exits when this process does (desktop_runtime/lifecycle.py).
    .env("CAUSLY_PARENT_PID", std::process::id().to_string())
    .stdin(Stdio::null())
    .stdout(Stdio::from(log.try_clone()?))
    .stderr(Stdio::from(log));
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    command.creation_flags(CREATE_NO_WINDOW);
  }
  Ok(command.spawn()?)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    .plugin(tauri_plugin_shell::init())
    .plugin(tauri_plugin_dialog::init())
    .plugin(tauri_plugin_process::init())
    .manage(SidecarState(Mutex::new(None)))
    .manage(RuntimeToken(new_token()))
    .invoke_handler(tauri::generate_handler![runtime_token, stop_runtime])
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }

      // Self-update from GitHub Releases (see "updater" in tauri.conf.json). The frontend asks
      // for updates and installs them (src/lib/tauri.ts).
      #[cfg(desktop)]
      app.handle().plugin(tauri_plugin_updater::Builder::new().build())?;

      // Start the bundled Python backend (desktop_runtime/main.py, built with PyInstaller
      // as causly-analyst-runtime, see desktop-app/scripts/build-sidecar.ps1). It binds to
      // 127.0.0.1:8765 and the Next.js frontend talks to it over HTTP/SSE
      // (see desktop-app/src/lib/runtime.ts).
      let token = app.state::<RuntimeToken>().0.clone();
      let child = spawn_runtime(app.handle(), token)?;
      *app.state::<SidecarState>().0.lock().unwrap() = Some(child);

      Ok(())
    })
    .build(tauri::generate_context!())
    .expect("error while building tauri application")
    .run(|app_handle, event| {
      // Make sure the sidecar doesn't outlive the window.
      if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
        if let Some(child) = app_handle.state::<SidecarState>().0.lock().unwrap().take() {
          stop_sidecar(child);
        }
      }
    });
}
