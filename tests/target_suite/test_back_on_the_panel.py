"""Target suite: with nobody at the panel, it keeps showing the WiseKiosk instance, and gets it back if it stops."""

import operator
from collections.abc import Callable
from pathlib import Path

import pytest
from board import Board
from board.network import SUSTAINED_LOAD_SECONDS, Link
from board_base import NEEDS_POWER_SWITCH, BoardTest, case

# what "back" is read as: the instance on the panel; its page served with the browser running; the
# browser finished loading the instance's page
ON_PANEL = operator.attrgetter("app.on_panel")
UP = operator.attrgetter("app.is_up")
LOADED = operator.attrgetter("app.loaded_the_instance")
CLOCK_WITH_SECONDS = Path(__file__).resolve().parent / "clock-seconds.json"
SENDS_UPDATE = [pytest.mark.sends_update]
# how long after any stop the panel has to be back: TST008 Sustained network load
BACK_WITHIN_SECONDS = 60


class TestBackOnThePanel(BoardTest):
    """With nobody at the panel, the appliance brings the instance back after a fault or a restart."""

    @pytest.mark.parametrize(
        ("requirement", "fault", "back", "bound_s"),
        [
            case("TST001", lambda board: board.app.browser.kill(), ON_PANEL, 45),
            case("TST032", lambda board: board.app.backend.kill(), ON_PANEL, 60),
            case("TST034", lambda board: board.app.kill_backend_while_browser_starts(), ON_PANEL, 60),
            case("TST004", lambda board: board.crash_kernel(), UP, 100),
            case("TST002", lambda board: board.cut_power(), UP, 60, marks=[NEEDS_POWER_SWITCH]),
            case("TST011", lambda board: board.restart(), UP, 60),
            case("TST012", lambda board: board.cut_power(), LOADED, 110, marks=[NEEDS_POWER_SWITCH]),
            case("TST033", lambda board: board.app.restart_with_backend_held(), ON_PANEL, 60),
            case(
                "TST003",
                lambda board: board.updates.cut_power_while_writing(board.updates.bundles.new_build),
                UP,
                60,
                marks=[*SENDS_UPDATE, pytest.mark.periodic, NEEDS_POWER_SWITCH],
            ),
        ],
    )
    def test_back_after_a_fault(
        self,
        requirement: str,
        fault: Callable[[Board], float],
        back: Callable[[Board], Callable[[], bool]],
        bound_s: float,
    ) -> None:
        """A fault or a restart with the instance on the panel, then the time until the instance is back.

        Args:
            requirement: the item.
            fault: the item's stimulus; returns the instant its time counts from.
            back: the board's read of whether the instance is back, as the item judges it.
            bound_s: the item's bound.
        """
        self.record(requirement=requirement)
        self.board.app.turn_the_inspector_on()
        self.board.app.wait_until_on_panel()

        since = fault(self.board)
        back_s = self.board.seconds_until(back(self.board), since=since)

        self.record(back_s=back_s)
        assert back_s <= bound_s, f"back after {back_s} s; {requirement}'s bound is {bound_s} s"

    @pytest.mark.parametrize(
        ("requirement", "every_load", "bound_s"),
        [case("TST041", False, 60), case("TST042", True, 150)],
    )
    def test_back_after_the_wifi_chip_fails(self, requirement: str, every_load: bool, bound_s: float) -> None:
        """A restart whose next boot has its WiFi chip fail before it joins its network, then the time until up.

        Args:
            requirement: the item.
            every_load: whether the chip also fails every time it is started again in that boot.
            bound_s: the item's bound.
        """
        self.record(requirement=requirement)
        self.board.app.turn_the_inspector_on()
        self.board.app.wait_until_on_panel()

        with self.board.network.chip_failure.restart_with(every_load=every_load) as failure:
            back_s = self.board.seconds_until(self.board.app.is_up, since=failure.since)
        interface = self.board.network.answering_interface()

        self.record(stimulus=failure.stimulus, back_s=back_s, interface=interface)
        assert back_s <= bound_s, f"back after {back_s} s; {requirement}'s bound is {bound_s} s"
        assert interface == "wlan0", (
            f"the appliance answered over {interface}, not its WiFi, so it is not shown back on its network"
        )

    def test_comes_up_on_default_config(self) -> None:
        """TST036: restart the board holding no config; the page is served on the image default config within 60 s.

        The board's own config must differ from the default, or the default served could be the board's own.
        """
        self.record(requirement="TST036")
        config = self.board.app.config
        # confirmed before the restart, not after the asserts: by then the live config is the seeded default
        config.confirm_a_loss_would_show(config.sha256())

        back_s = self.board.seconds_until(self.board.app.is_up, since=config.boot_without_config())
        served, default = self.board.app.served_config_sha256(), config.default_sha256()

        self.record(back_s=back_s, config_sha256_served=served, config_sha256_default=default)
        assert back_s <= 60, f"up after {back_s} s; TST036's bound is 60 s"
        assert served is not None, "the board served no config"
        assert served == default, f"the board serves config {served}, not the image default {default}"

    @pytest.mark.periodic
    @pytest.mark.sends_update
    def test_new_application_build(self) -> None:
        """TST006: install a different WiseKiosk build over the air; the instance is on the panel once restarted.

        The update is judged taken before the panel is timed: an update that is not taken leaves no
        restart into it to time from.
        """
        self.record(requirement="TST006")
        new_build = self.board.updates.bundles.new_build
        self.board.app.turn_the_inspector_on()
        self.board.app.wait_until_on_panel()

        update = self.board.updates.install_and_restart(new_build)

        self.record(install_rc=update.returncode)
        assert update.returncode == 0, f"the install returned {update.returncode}: {update.output}"
        assert update.booted_after != update.booted_before, "the board did not restart into the update"

        back_s = self.board.seconds_until(self.board.app.on_panel, since=update.restarted_at)

        self.record(back_s=back_s)
        assert back_s <= 160, f"on the panel after {back_s} s; TST006's bound is 160 s"

    def test_frozen_page_recovered(self) -> None:
        """TST005: freeze the page showing a clock with seconds, then time until the panel is changing again.

        The time is read from the buffers the panel shows; once it is back, its picture must be changing too.
        """
        self.record(requirement="TST005")
        self.board.app.turn_the_inspector_on()
        self.board.app.config.use(CLOCK_WITH_SECONDS)
        self.board.app.wait_until_on_panel()

        since = self.board.app.freeze_page()
        back_s = self.board.seconds_until(self.board.screen.is_changing, since=since, reads=3)

        self.record(back_s=back_s)
        assert back_s <= 60, f"changing again after {back_s} s; TST005's bound is 60 s"

        picture_changes = self.board.screen.picture_changes()

        self.record(picture_changes=picture_changes)
        assert picture_changes, f"{back_s} s after the freeze the panel's buffers changed, but its picture did not"

    def test_sustained_network_load(self) -> None:
        """TST008: load the network; no time off the panel, through the load and after it, may pass 60 s.

        The board's link is read first; the call is invalid before any load if the link cannot be read or the
        board sends at or below `LINK_FLOOR_MBIT`, 802.11b's top rate. A link above the floor is not taken to
        carry the load; `Load.confirm_applied` judges that.
        """
        self.record(requirement="TST008")
        link = self.board.network.link()
        self.record(**Link.properties(link))
        self.board.network.confirm_link_carries_load(link)
        self.board.app.turn_the_inspector_on()
        self.board.app.wait_until_on_panel()

        with self.board.network.load(seconds=SUSTAINED_LOAD_SECONDS) as load:
            longest_off_s = self.board.longest_lapse_s(
                self.board.app.on_panel, over=SUSTAINED_LOAD_SECONDS + BACK_WITHIN_SECONDS
            )

        self.record(longest_off_s=longest_off_s, load_mb_s=round(load.mb_s, 2))
        assert longest_off_s <= BACK_WITHIN_SECONDS, (
            f"off the panel for {longest_off_s} s; TST008 allows {BACK_WITHIN_SECONDS} s"
        )
        load.confirm_applied()


class TestPanelNeverBlanks(BoardTest):
    """With nobody at the panel, nothing blanks it."""

    def test_display_blanking_disabled(self) -> None:
        """TST007: the screen is powered, and the console does not blank it."""
        self.record(requirement="TST007")

        power, console_blank_s = self.board.screen.blanking()

        self.record(power=power, console_blank_s=console_blank_s)
        assert power == "On", f"the screen's power is {power}"
        assert console_blank_s == 0, f"the console blanks the screen after {console_blank_s} s"
