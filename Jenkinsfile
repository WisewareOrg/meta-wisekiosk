// Builds the image for each board type, checks it, and tests it on that type's bench board. A
// merge-queue entry runs every board type and posts one `bench-pipeline (<machine>)` check for each;
// any other run takes its job's parameters:
//   BENCH_MACHINE  a board type, or `all`
//   BUILD          off: test the board as it is, installing nothing
//   PYTEST_ARGS    further arguments for the target suite
// The jobs define the parameters, so each keeps its own defaults.
properties([buildDiscarder(logRotator(daysToKeepStr: '365', artifactDaysToKeepStr: '14'))])

def queued = (env.BRANCH_NAME ?: '').startsWith('gh-readonly-queue/')
def boardTypes = ['raspberrypi0-wifi', 'raspberrypi3-64']
def machines = queued || params.BENCH_MACHINE == 'all' ? boardTypes : [params.BENCH_MACHINE]
def build = queued || params.BUILD
def pytestArgs = queued ? '' : params.PYTEST_ARGS
// a soak holds the board for a day
def hours = pytestArgs.contains('--soak') ? 30 : 5

def check(boolean queued, String machine, Map result) {
    if (queued) {
        publishChecks([name: "bench-pipeline (${machine})", detailsURL: env.BUILD_URL] + result)
    }
}

// Checks out `commit`, or the branch's newest when it is empty, with no file the commit does not hold; an
// ignored one stays. Returns the commit.
def source(String commit) {
    def found = checkout(scm).GIT_COMMIT
    if (commit && commit != found) {
        sh "git checkout -q --detach ${commit}"
    }
    sh 'git clean -ffdq'
    return commit ?: found
}

def image(String machine) {
    def commit = ''
    node('yocto') {
        commit = source('')
        try {
            sh 'mise trust -q && mise exec -- uv sync --locked'
            sh 'mise exec -- uv run --locked just build'
            sh 'mise exec -- uv run --locked just kiosk-bundle'
            sh 'cache-push'
            sh 'rm -rf records && mise exec -- uv run --locked pytest tests/host_suite -v --capture=tee-sys --junitxml=records/host.xml'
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
    return commit
}

def board(String machine, String built, String pytestArgs) {
    node("board-${machine}") {
        source(built)
        try {
            sh 'rm -rf records && mise trust -q && mise exec -- uv sync --locked'
            def candidate = ''
            if (built) {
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

// What this run will do, for a view to show what is still to come: Jenkins says nothing of a stage before it starts.
echo 'bench-plan ' + groovy.json.JsonOutput.toJson(
    [v: 1, lanes: machines.collect { [board: it, parts: build ? ['build', 'host', 'board'] : ['board']] }])

timestamps {
    timeout(time: hours, unit: 'HOURS') {
        parallel machines.collectEntries { machine ->
            [(machine): {
                withEnv(["BENCH_MACHINE=${machine}", 'PYTHONUNBUFFERED=1']) {
                    def passed = false
                    def built = ''
                    check(queued, machine, [status: 'IN_PROGRESS', title: 'building and testing'])
                    try {
                        if (build) {
                            stage("image (${machine})") { built = image(machine) }
                        }
                        stage("board (${machine})") { board(machine, built, pytestArgs) }
                        passed = true
                    } finally {
                        check(queued, machine, passed
                            ? [status: 'COMPLETED', conclusion: 'SUCCESS', title: 'the board passed']
                            : [status: 'COMPLETED', conclusion: 'FAILURE', title: 'the build or the board tests failed'])
                    }
                }
            }]
        }
    }
}
