# Builds and runs the unit tests of the C files the kiosk recipes compile, which docs/testing.md §"Unit tests"
# describes. Per unit, <recipe>/<unit>_test_exports.c is the shipped files/<unit>.c compiled as C, with its calls
# redirected to the mocks of <recipe>/mocks/<unit>_mock.c; <recipe>/<unit>_test.cpp holds its GoogleTest cases. The
# build reads CFLAGS, CXXFLAGS and LDFLAGS from the environment, where the shared C check sets the coverage, sanitizer
# and warning flags, and writes the compilation database cppcheck reads, one entry per source. check runs every
# binary, and fails if one fails or exits before its tests finish.
#   make -C meta-wisekiosk/recipes-core check

export GTEST_SHUFFLE := 1
export GTEST_REPEAT := 3

# g++ as a C compiler: the shared C check puts only g++ of its pinned toolchain on the PATH, and reads the coverage
# counts with that toolchain's gcov, which cannot read the counts of another compiler's version, such as the cc of
# the host. Each source compiles alone with -c, since g++ given two sources compiles the second as C++.
ifeq ($(origin CC),default)
CC := g++ -x c
endif

# The board's dialect: poky's GCC 13 compiles the recipes at its default, which they do not state.
std := -std=gnu17

gtest := $(shell mise where conda:gtest)
build := $(abspath ../../build/c-tests)
units := kiosk-bootprof/kiosk-bootprof kiosk-drmgrab/kiosk-drmgrab kiosk-session/kiosk-browser

includes_kiosk-bootprof/kiosk-bootprof := -Itesting -Ikiosk-bootprof/mocks
includes_kiosk-drmgrab/kiosk-drmgrab := -Itesting -Ikiosk-drmgrab/mocks
includes_kiosk-session/kiosk-browser := -Itesting -Ikiosk-session/mocks

mock_headers = $(wildcard $(dir $(1))mocks/*.h $(dir $(1))mocks/*/*.h)
cxx_std := -std=c++17 -isystem $(gtest)/include
gtest_libs := -L$(gtest)/lib -Wl,-rpath,$(gtest)/lib -lgmock -lgtest_main -lgtest -pthread

define unit
$$(build)/$(notdir $(1))_test.o: $(1)_test.cpp $(1)_test_exports.h $$(call mock_headers,$(1)) testing/streams.hpp
	mkdir -p $$(build)
	$$(CXX) $$(CXXFLAGS) $$(cxx_std) $$(includes_$(1)) -c -o $$@ $$<

$$(build)/$(notdir $(1))_test_exports.o: $(1)_test_exports.c $(1)_test_exports.h $(dir $(1))files/$(notdir $(1)).c \
		$$(call mock_headers,$(1))
	mkdir -p $$(build)
	$$(CC) $$(CFLAGS) $$(std) $$(includes_$(1)) -c -o $$@ $$<

$$(build)/$(notdir $(1))_mock.o: $(dir $(1))mocks/$(notdir $(1))_mock.c $$(call mock_headers,$(1))
	mkdir -p $$(build)
	$$(CC) $$(CFLAGS) $$(std) $$(includes_$(1)) -c -o $$@ $$<

$$(build)/$(notdir $(1))_test: $$(build)/$(notdir $(1))_test.o $$(build)/$(notdir $(1))_test_exports.o \
		$$(build)/$(notdir $(1))_mock.o
	$$(CXX) $$(CXXFLAGS) -o $$@ $$^ $$(LDFLAGS) $$(gtest_libs)
endef

# One compilation database entry: the source, its compiler and flags, and its object.
define entry
{"directory": "$(CURDIR)", "file": "$(CURDIR)/$(1)", "command": "$(2) -c -o $(build)/$(3) $(1)"}
endef

# A unit's three entries: its test, its exports unit and its mocks.
define unit_entries
$(call entry,$(1)_test.cpp,$(CXX) $(CXXFLAGS) $(cxx_std) $(includes_$(1)),$(notdir $(1))_test.o), \
$(call entry,$(1)_test_exports.c,$(CC) $(CFLAGS) $(std) $(includes_$(1)),$(notdir $(1))_test_exports.o), \
$(call entry,$(dir $(1))mocks/$(notdir $(1))_mock.c,$(CC) $(CFLAGS) $(std) $(includes_$(1)),$(notdir $(1))_mock.o)
endef

comma := ,
entries := $(call unit_entries,$(firstword $(units)))$(foreach u,$(wordlist 2,$(words $(units)),$(units)),$(comma) \
	$(call unit_entries,$(u)))

binaries := $(foreach u,$(units),$(build)/$(notdir $(u))_test)

.PHONY: check
check: $(build)/compile_commands.json $(binaries)
	status=0; \
	for binary in $(binaries); do \
		rm -f $$binary.running; \
		TEST_PREMATURE_EXIT_FILE=$$binary.running $$binary || status=1; \
		if [ -e $$binary.running ]; then echo "$$binary: exited before its tests finished" >&2; status=1; fi; \
	done; \
	exit $$status

$(foreach u,$(units),$(eval $(call unit,$(u))))

$(build)/compile_commands.json: Makefile
	mkdir -p $(build)
	printf '[\n%s\n]\n' '$(entries)' > $@
