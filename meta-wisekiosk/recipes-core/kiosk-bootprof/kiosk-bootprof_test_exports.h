/** What kiosk-bootprof_test_exports.c gives kiosk-bootprof_test.cpp of files/kiosk-bootprof.c. */
#ifndef KIOSK_BOOTPROF_TEST_EXPORTS_H
#define KIOSK_BOOTPROF_TEST_EXPORTS_H

#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * The sampler's main, renamed.
 * @param argc The argument count.
 * @param argv The arguments.
 * @return Its exit status.
 */
int kiosk_bootprof_main(int argc, char** argv);

/** NCPU: the fields of the /proc/stat cpu line a sample holds. */
extern const uint32_t kiosk_bootprof_ncpu;
/** NDISK: the fields of the disk's stat file a sample holds. */
extern const uint32_t kiosk_bootprof_ndisk;
/** MAX_MODS: the modules the table holds. */
extern const uint32_t kiosk_bootprof_max_mods;
/** MAX_SAMPLES: the samples the buffer holds. */
extern const uint32_t kiosk_bootprof_max_samples;
/** MODNAME: the bytes of a module's name field. */
extern const uint32_t kiosk_bootprof_modname;
/** LINE: the bytes of the buffer one output line is formatted in. */
extern const uint32_t kiosk_bootprof_line;
/** BOOTID: the bytes of the buffer the boot id is read into. */
extern const uint32_t kiosk_bootprof_bootid;

/** The sampler's n_samples: the samples taken. */
extern uint32_t* const kiosk_bootprof_n_samples;
/** The sampler's n_late: the samples that missed their grid slot. */
extern uint32_t* const kiosk_bootprof_n_late;
/** The sampler's n_mods: the modules in the table. */
extern uint32_t* const kiosk_bootprof_n_mods;
/** The sampler's mods_overflow: a module was seen with the table full. */
extern int32_t* const kiosk_bootprof_mods_overflow;
/** The sampler's fd_stat: the descriptor of /proc/stat. */
extern int32_t* const kiosk_bootprof_fd_stat;
/** The sampler's fd_disk: the descriptor of the disk's stat file. */
extern int32_t* const kiosk_bootprof_fd_disk;
/** The sampler's fd_load: the descriptor of /proc/loadavg. */
extern int32_t* const kiosk_bootprof_fd_load;
/** The sampler's fd_mods: the descriptor of /proc/modules. */
extern int32_t* const kiosk_bootprof_fd_mods;
/** The sampler's out_path: the profile's path, less its boot id. */
extern const char** const kiosk_bootprof_out_path;
/** The sampler's dev_name: the disk sampled. */
extern const char** const kiosk_bootprof_dev_name;
/** The sampler's interval_ms: the milliseconds between samples. */
extern uint32_t* const kiosk_bootprof_interval_ms;
/** The sampler's stop_now: a signal asked it to stop. */
extern volatile sig_atomic_t* const kiosk_bootprof_stop_now;

/** Give every static the sampler holds the value it had when the first test began. */
void kiosk_bootprof_reset(void);

/**
 * Set one sample.
 * @param at Its index, below kiosk_bootprof_max_samples.
 * @param up_ns Its time.
 * @param cpu Its kiosk_bootprof_ncpu CPU fields.
 * @param disk Its kiosk_bootprof_ndisk disk fields.
 * @param nrun Its runnable tasks.
 * @param nproc Its tasks.
 */
void kiosk_bootprof_put_sample(uint32_t at,
                               uint64_t up_ns,
                               const uint64_t* cpu,
                               const uint64_t* disk,
                               uint32_t nrun,
                               uint32_t nproc);

/**
 * Set one module.
 * @param at Its index, below kiosk_bootprof_max_mods.
 * @param name Its name, shorter than kiosk_bootprof_modname.
 * @param first_ns The time it was first seen.
 */
void kiosk_bootprof_put_module(uint32_t at, const char* name, uint64_t first_ns);

/**
 * Read one module back.
 * @param at Its index, below kiosk_bootprof_max_mods.
 * @param first_ns Receives the time it was first seen.
 * @return Its name field, kiosk_bootprof_modname bytes.
 */
const char* kiosk_bootprof_module(uint32_t at, uint64_t* first_ns);

/**
 * The sampler's on_signal.
 * @param sig The signal.
 */
void kiosk_bootprof_on_signal(int32_t sig);

/**
 * The sampler's reread.
 * @param fd The descriptor.
 * @param buf Receives the text.
 * @param cap Its size.
 * @return The length read, or -1.
 */
ssize_t kiosk_bootprof_reread(int fd, char* buf, size_t cap);

/**
 * The sampler's parse_ulls.
 * @param s The text.
 * @param out Receives the values.
 * @param want How many to parse at most.
 * @return Whether every value wanted was parsed.
 */
bool kiosk_bootprof_parse_ulls(const char* s, uint64_t* out, uint32_t want);

/**
 * The sampler's read_cpu.
 * @param out Receives kiosk_bootprof_ncpu fields.
 * @return 0, or -1.
 */
int32_t kiosk_bootprof_read_cpu(uint64_t* out);

/**
 * The sampler's read_disk.
 * @param out Receives kiosk_bootprof_ndisk fields.
 * @return 0, or -1.
 */
int32_t kiosk_bootprof_read_disk(uint64_t* out);

/**
 * The sampler's read_load.
 * @param nrun Receives the runnable tasks.
 * @param nproc Receives the tasks.
 * @return 0, or -1.
 */
int32_t kiosk_bootprof_read_load(uint32_t* nrun, uint32_t* nproc);

/**
 * The sampler's scan_modules.
 * @param now The time of the scan.
 */
void kiosk_bootprof_scan_modules(uint64_t now);

/**
 * The sampler's note_module.
 * @param p The text holding the module's name.
 * @param len The name's length.
 * @param now The time of the scan.
 */
void kiosk_bootprof_note_module(const char* p, size_t len, uint64_t now);

/** The sampler's sample_all. */
void kiosk_bootprof_sample_all(void);

/**
 * The sampler's now_ns.
 * @return The monotonic time.
 */
uint64_t kiosk_bootprof_now_ns(void);

/**
 * The sampler's flush_output.
 * @return Whether the profile was all written.
 */
bool kiosk_bootprof_flush_output(void);

#ifdef __cplusplus
}
#endif

#endif
