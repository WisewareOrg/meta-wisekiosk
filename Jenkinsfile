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

// A board type's turns on an agent, in order, each holding its steps. The run is made from this list, and
// so is the plan it prints.
def turns(String machine, boolean build, String pytestArgs) {
    def image = [runs_on: 'yocto', steps: [
        [id: 'build', kind: 'build', label: 'Build', action: { buildImage(machine) }],
        [id: 'host', kind: 'test', label: 'Host tests', action: { hostTests() }]
    ]]
    def board = [runs_on: "board-${machine}".toString(), steps: [
        [id: 'board', kind: 'test', label: 'Board tests', action: { boardTests(machine, build, pytestArgs) }]
    ]]
    return build ? [image, board] : [board]
}

def buildImage(String machine) {
    try {
        sh 'mise exec -- uv run --locked just build'
        sh 'mise exec -- uv run --locked just kiosk-bundle'
    } finally {
        keepRecords(machine)
    }
    sh 'tools/cache-push.sh'
    sh '''
        rm -rf build/out && mkdir build/out
        cp -L "$(mise exec -- uv run --locked just --evaluate kiosk-bundle-file)" build/out/
        card="$(mise exec -- uv run --locked just --evaluate wic-file)"
        image="build/out/$BENCH_MACHINE-$(git rev-parse HEAD).wic"
        cp -L "$card" "$image.bz2"
        cp -L "${card%.bz2}.bmap" "$image.bmap"
    '''
    stash name: "bundle-${machine}", includes: 'build/out/*.raucb'
}

// Archives what Yocto wrote about the build. Its own failure is logged and changes no result.
def keepRecords(String machine) {
    catchError(buildResult: 'SUCCESS', stageResult: 'SUCCESS', catchInterruptions: false) {
        sh '''
            mkdir -p records
            cd build
            { ls -d "tmp-$BENCH_MACHINE/buildstats" buildhistory/images || true; find buildhistory/packages -name latest; } |
                tar czf "../records/$BENCH_MACHINE.tar.gz" -T -
        '''
        archiveArtifacts artifacts: "records/${machine}.tar.gz", allowEmptyArchive: true
    }
}

def hostTests() {
    suite('tests/host_suite', '')
    archiveArtifacts artifacts: 'build/out/*', fingerprint: true
}

def boardTests(String machine, boolean build, String pytestArgs) {
    def candidate = ''
    if (build) {
        sh 'rm -rf build/out'
        unstash "bundle-${machine}"
        candidate = '--bench-candidate "$(git rev-parse HEAD)" --bench-image "$(realpath build/out/*.raucb)"'
    }
    suite('tests/target_suite', "--lg-env /board/env.yaml ${candidate} ${pytestArgs}")
}

def suite(String path, String arguments) {
    sh 'rm -rf records'
    try {
        sh "mise exec -- uv run --locked pytest ${path} -v --capture=tee-sys --junitxml=records/suite.xml ${arguments}"
    } finally {
        junit testResults: 'records/suite.xml', allowEmptyResults: true
    }
}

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

def lanes = machines.collectEntries { machine -> [(machine): turns(machine, build, pytestArgs)] }

// Jenkins says nothing of a stage before it starts. docs/testing.md, "Running it", gives the fields.
echo 'bench-plan ' + groovy.json.JsonOutput.toJson([v: 2, lanes: lanes.collect { machine, turns ->
    [lane: machine, steps: turns.collectMany { turn ->
        turn.steps.collect { [id: it.id, kind: it.kind, label: it.label, runs_on: turn.runs_on] }
    }]
}])

timestamps {
    timeout(time: hours, unit: 'HOURS') {
        parallel lanes.collectEntries { machine, turns ->
            [(machine): {
                withEnv(["BENCH_MACHINE=${machine}", 'PYTHONUNBUFFERED=1']) {
                    def passed = false
                    check(queued, machine, [status: 'IN_PROGRESS', title: 'building and testing'])
                    try {
                        // Steps in one turn share the agent, so nothing rebuilds the tree between them.
                        turns.each { turn ->
                            node(turn.runs_on) {
                                ws('kiosk-tree') {  // docs/testing.md, "Running it"
                                    source(run)
                                    sh 'mkdir -p local && ln -sfnT "$PIPELINE_KEYS_DIR" local/keys'
                                    sh 'mise trust -q && mise exec -- uv sync --locked'
                                    // The commit being built, which compose.yaml writes for a build by hand
                                    writeFile file: 'meta-wisekiosk/conf/build-rev.inc', text: "KIOSK_BUILDINFO_REV = '${run.commit}'\n"
                                    turn.steps.each { step -> stage("${step.label} (${machine})") { step.action() } }
                                }
                            }
                        }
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
