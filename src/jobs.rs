//! Kubernetes is the execution boundary. The local child backend is opt-in for tests.
use crate::{controller::Work, *};
use k8s_openapi::api::batch::v1::Job;
use kube::{
    Api, Client, ResourceExt,
    api::{DeleteParams, PostParams, Preconditions},
};
use tokio::{
    process::{Child, Command},
    sync::Mutex,
};

pub enum Backend {
    Cluster {
        jobs: Api<Job>,
        claim: String,
        lab: bool,
    },
    Local {
        python: String,
        /// The code of each release, by its image, for a demo that has no images to run.
        code: BTreeMap<String, String>,
        children: Mutex<BTreeMap<i64, Child>>,
    },
}
pub enum Observed {
    Running(String),
    Complete,
    Failed,
    Gone,
}

// PORT: set model identity, resources and volume policy for the execution namespace.
fn manifest(work: &Work, claim: &str, lab: bool) -> Value {
    let mut mounts = vec![json!({"name":"store","mountPath":"/work","subPath":work.attempt})];
    if let Some(compare) = &work.compare_path {
        mounts
            .push(json!({"name":"store","mountPath":"/compare","subPath":compare,"readOnly":true}));
    }
    if let Some(base) = &work.base_path {
        mounts.push(json!({"name":"store","mountPath":"/base","subPath":base,"readOnly":true}));
    }
    let mut bases = serde_json::Map::new();
    for (id, prefix) in work.bases() {
        let path = format!("/bases/{id}");
        mounts.push(json!({"name":"store","mountPath":path,"subPath":prefix,"readOnly":true}));
        bases.insert(id.to_string(), json!(path));
    }
    mounts.push(json!({"name":"tmp","mountPath":"/tmp"}));
    let ident = format!("tr-{}", work.attempt);
    json!({
      "apiVersion":"batch/v1","kind":"Job","metadata":{"name":ident,
        "labels":{"app.kubernetes.io/managed-by":"trellis-runner","trellis-attempt":work.attempt}},
      "spec":{"backoffLimit":0,"activeDeadlineSeconds":900,"ttlSecondsAfterFinished":86400,
        "template":{"metadata":{"labels":{"trellis-attempt":work.attempt}},
        "spec":{"restartPolicy":"Never","serviceAccountName":"trellis-model","automountServiceAccountToken":false,
          "securityContext":{"runAsNonRoot":true,"runAsUser":10001,"runAsGroup":10001,"seccompProfile":{"type":"RuntimeDefault"}},
          "volumes":[{"name":"store","persistentVolumeClaim":{"claimName":claim}},{"name":"tmp","emptyDir":{"sizeLimit":"128Mi"}}],
          "containers":[{"name":"model","image":work.image,"imagePullPolicy":if lab {"Never"}else{"IfNotPresent"},
            "securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true},
            "env":[{"name":"JOB_DIR","value":"/work"},{"name":"POD_UID","valueFrom":{"fieldRef":{"fieldPath":"metadata.uid"}}},{"name":"BASES","value":Value::Object(bases).to_string()}],
            "volumeMounts":mounts,
            "resources":{"requests":{"cpu":"250m","memory":"300Mi"},"limits":{"cpu":"2","memory":"1450Mi"}}
          }]
        }}}
    })
}

impl Backend {
    pub async fn open(image: &str) -> Result<Self> {
        if let Ok(python) = env::var("RUNNER_LOCAL_PYTHON") {
            ensure!(
                setting("RUNNER_DEMO", "") == "1",
                "local execution requires explicit demo mode"
            );
            return Ok(Self::Local {
                python,
                code: serde_json::from_str(&setting("RUNNER_LOCAL_CODE", "{}"))?,
                children: Mutex::new(BTreeMap::new()),
            });
        }
        let ns = env::var("RUNNER_NAMESPACE")?;
        let claim = env::var("RUNNER_CLAIM")?;
        let lab = setting("RUNNER_OFFLINE_LAB", "") == "1";
        ensure!(lab || pinned(image), "model image must be pinned by digest");
        let client = Client::try_default().await?;
        Ok(Self::Cluster {
            jobs: Api::namespaced(client, &ns),
            claim,
            lab,
        })
    }

    pub async fn observe(&self, w: &Work, root: &std::path::Path) -> Result<Observed> {
        match self {
            Self::Local {
                python,
                code,
                children,
            } => {
                let mut children = children.lock().await;
                if w.cancelling() {
                    if let Some(mut c) = children.remove(&w.id) {
                        let _ = c.kill().await;
                    }
                    return Ok(Observed::Gone);
                }
                if let Some(child) = children.get_mut(&w.id) {
                    return match child.try_wait()? {
                        Some(status) => {
                            children.remove(&w.id);
                            Ok(if status.success() {
                                Observed::Complete
                            } else {
                                Observed::Failed
                            })
                        }
                        None => Ok(Observed::Running(w.attempt.clone())),
                    };
                }
                if w.job_uid.is_some() {
                    return Ok(Observed::Failed);
                }
                let mut cmd = Command::new(python);
                cmd.env_clear()
                    .env("PATH", "/usr/bin:/bin")
                    .env("OPENBLAS_NUM_THREADS", "1")
                    .env("OMP_NUM_THREADS", "1")
                    .env("PYTHONDONTWRITEBYTECODE", "1")
                    .env("JOB_DIR", root.join(&w.attempt))
                    .env("POD_UID", "local")
                    .args(["-B", "-m", "trellis_worker"])
                    .kill_on_drop(true);
                if let Some(path) = code.get(&w.image) {
                    cmd.env("PYTHONPATH", path);
                }
                let bases: BTreeMap<String, PathBuf> = w
                    .bases()
                    .into_iter()
                    .map(|(id, prefix)| (id.to_string(), root.join(prefix)))
                    .collect();
                cmd.env("BASES", serde_json::to_string(&bases)?);
                if let Some(p) = &w.compare_path {
                    cmd.env("COMPARE_DIR", root.join(p));
                }
                if let Some(p) = &w.base_path {
                    cmd.env("BASE_DIR", root.join(p));
                }
                children.insert(w.id, cmd.spawn()?);
                Ok(Observed::Running(w.attempt.clone()))
            }
            Self::Cluster { jobs, claim, lab } => {
                ensure!(*lab || pinned(&w.image), "release must be immutable");
                let name = format!("tr-{}", w.attempt);
                let job = match jobs.get_opt(&name).await? {
                    Some(job) => job,
                    None if w.cancelling() => return Ok(Observed::Gone),
                    None if w.job_uid.is_some() => return Ok(Observed::Failed),
                    None => {
                        let job: Job = serde_json::from_value(manifest(w, claim, *lab))?;
                        jobs.create(&PostParams::default(), &job).await?
                    }
                };
                let uid = job.uid().context("Job without UID")?;
                let pod = job
                    .spec
                    .as_ref()
                    .and_then(|s| s.template.spec.as_ref())
                    .context("missing pod")?;
                ensure!(
                    job.labels().get("trellis-attempt") == Some(&w.attempt)
                        && w.job_uid.as_ref().is_none_or(|u| u == &uid)
                        && pod.containers.first().and_then(|c| c.image.as_ref()) == Some(&w.image),
                    "unexpected Job owner or image"
                );
                if w.cancelling() {
                    if job.metadata.deletion_timestamp.is_none() {
                        let mut delete = DeleteParams::foreground();
                        delete.preconditions = Some(Preconditions {
                            uid: Some(uid.clone()),
                            resource_version: None,
                        });
                        jobs.delete(&name, &delete).await?;
                    }
                    return Ok(Observed::Running(uid));
                }
                if let Some(conditions) = job.status.and_then(|s| s.conditions) {
                    for c in conditions.into_iter().filter(|c| c.status == "True") {
                        match c.type_.as_str() {
                            "Complete" => return Ok(Observed::Complete),
                            "Failed" => return Ok(Observed::Failed),
                            _ => (),
                        }
                    }
                }
                Ok(Observed::Running(uid))
            }
        }
    }
}

pub fn pinned(image: &str) -> bool {
    image.split_once("@sha256:").is_some_and(|(repo, d)| {
        !repo.is_empty() && d.len() == 64 && d.bytes().all(|b| b.is_ascii_hexdigit())
    })
}

#[test]
fn pinning_requires_a_complete_digest() {
    assert!(pinned(&format!(
        "registry.example/test@sha256:{}",
        "a".repeat(64)
    )));
    for name in ["test:latest", "test@sha256:aaa", "@sha256:123"] {
        assert!(!pinned(name));
    }
}

#[test]
fn a_check_mounts_each_saved_run_read_only_and_runs_the_candidate_image() {
    let mut work = crate::controller::tests::work();
    work.image = "candidate".into();
    work.context = json!({"bases":[{"run_id":4,"prefix":"a/pod"},{"run_id":7,"prefix":"b/pod"}]});
    let job = manifest(&work, "claim", false);
    let container = &job["spec"]["template"]["spec"]["containers"][0];
    assert_eq!(container["image"], "candidate");
    let mounts = container["volumeMounts"].as_array().unwrap();
    for (id, prefix) in [(4, "a/pod"), (7, "b/pod")] {
        let path = format!("/bases/{id}");
        let mount = mounts.iter().find(|m| m["mountPath"] == path).unwrap();
        assert_eq!(mount["subPath"], prefix);
        assert_eq!(mount["readOnly"], true);
    }
    assert_eq!(
        container["env"][2]["value"],
        r#"{"4":"/bases/4","7":"/bases/7"}"#
    );
}
