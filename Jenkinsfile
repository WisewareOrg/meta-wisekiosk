// Builds the image for each board type, checks it, and tests it on that type's bench board. A
// merge-queue entry runs every board type and posts one `bench-pipeline (<machine>)` check for each.
// The job parameters are in docs/testing.md, "Running it".
def queued = (env.BRANCH_NAME ?: '').startsWith('gh-readonly-queue/')
// Retention: docs/testing.md, "Running it".
if (queued) {
    properties([buildDiscarder(logRotator(daysToKeepStr: '365', artifactDaysToKeepStr: '14'))])
}
def boardTypes = ['raspberrypi0-wifi', 'raspberrypi3-64']
def machines = queued || params.BENCH_MACHINE == 'all' ? boardTypes : [params.BENCH_MACHINE]
def build = queued || params.BUILD
def run = [commit: '']
def pytestArgs = queued ? '' : params.PYTEST_ARGS
// a soak holds the board for a day
def hours = pytestArgs.contains('--soak') ? 30 : 5

def check(boolean queued, String machine, Map result) {
    if (queued) {
        publishChecks([name: "bench-pipeline (${machine})", detailsURL: env.BUILD_URL] + result)
    }
}

// Checks out the run's commit, which the first lane to get an agent fixes, with no file the commit does not
// hold; an ignored one stays.
def source(Map run) {
    def found = checkout(scm).GIT_COMMIT
    if (!run.commit) { run.commit = found }
    if (run.commit != found) {
        sh "git checkout -q --detach ${run.commit}"
    }
    sh 'git clean -ffdq'
}

def image(Map run, String machine) {
    node('yocto') {
        ws('kiosk-tree') {  // docs/testing.md, "Running it"
            source(run)
            try {
                sh 'rm -rf records && mise trust -q && mise exec -- uv sync --locked'
                sh 'mise exec -- uv run --locked just build'
                sh 'mise exec -- uv run --locked just kiosk-bundle'
                sh 'tools/cache-push.sh'
                sh 'mise exec -- uv run --locked pytest tests/host_suite -v --capture=tee-sys --junitxml=records/host.xml'
                sh '''
                    rm -rf build/out && mkdir build/out
                    cp -L "$(mise exec -- uv run --locked just --evaluate kiosk-bundle-file)" build/out/
                '''
                archiveArtifacts artifacts: 'build/out/*.raucb', fingerprint: true
                stash name: "bundle-${machine}", includes: 'build/out/*.raucb'
            } finally {
                junit testResults: 'records/host.xml', allowEmptyResults: true
            }
        }
    }
}

def board(Map run, String machine, boolean build, String pytestArgs) {
    node("board-${machine}") {
        ws('kiosk-tree') {  // docs/testing.md, "Running it"
            source(run)
            try {
                sh 'rm -rf records && mise trust -q && mise exec -- uv sync --locked'
                def candidate = ''
                if (build) {
                    sh 'rm -rf build/out'
                    unstash "bundle-${machine}"
                    candidate = '--bench-candidate "$(git rev-parse HEAD)" --bench-image "$(realpath build/out/*.raucb)"'
                }
                sh 'mise exec -- uv run --locked pytest tests/target_suite -v --capture=tee-sys --lg-env /board/env.yaml ' +
                    "--junitxml=records/target.xml ${candidate} ${pytestArgs}"
            } finally {
                junit testResults: 'records/target.xml', allowEmptyResults: true
            }
        }
    }
}

// What this run will do, for a view to show what is still to come: Jenkins says nothing of a stage before it starts.
echo 'bench-plan ' + groovy.json.JsonOutput.toJson(
    [v: 1, lanes: machines.collect { [board: it, parts: build ? ['build', 'host', 'board'] : ['board']] }])

timestamps {
    timeout(time: hours, unit: 'HOURS') {
        parallel machines.collectEntries { machine ->
            [(machine): {
                withEnv(["BENCH_MACHINE=${machine}", 'PYTHONUNBUFFERED=1']) {
                    def passed = false
                    check(queued, machine, [status: 'IN_PROGRESS', title: 'building and testing'])
                    try {
                        if (build) {
                            stage("image (${machine})") { image(run, machine) }
                        }
                        stage("board (${machine})") { board(run, machine, build, pytestArgs) }
                        passed = true
                    } finally {
                        check(queued, machine, passed
                            ? [status: 'COMPLETED', conclusion: 'SUCCESS', title: 'the board passed']
                            : [status: 'COMPLETED', conclusion: 'FAILURE', title: 'did not pass; see the run'])
                    }
                }
            }]
        }
    }
}
