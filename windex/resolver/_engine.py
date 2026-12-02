"""Builds ``RuntimePlan`` objects from an ``AppProfile`` and ``HostCapabilities``."""

import hashlib
import json
from dataclasses import asdict, replace

from windex.core.contracts import (
    AppProfile,
    Arch,
    Decision,
    GraphicsApi,
    HostCapabilities,
    PrefixAction,
    RunnerKind,
    RunnerRef,
    RuntimePlan,
)
from windex.resolver import _rules as rules

RESOLVER_VERSION = "1.0.0"
MAX_PLANS = 3  # primary plan plus the two retries allowed by Architecture section 6


def resolve(profile: AppProfile, host: HostCapabilities) -> RuntimePlan:
    """Return the preferred plan for ``profile`` on ``host``.

    Pure and deterministic. Raises ``HostUnsupportedError``
    (``RESOLVE_HOST_UNSUPPORTED``) or ``NoRunnerError`` (``RESOLVE_NO_RUNNER``).
    """
    return resolve_chain(profile, host)[0]


def resolve_chain(profile: AppProfile, host: HostCapabilities) -> tuple[RuntimePlan, ...]:
    """Return the preferred plan followed by up to two retry plans.

    Each plan's ``fallback_plan_id`` is the ``plan_id`` of the next one.
    Raises the same errors as :func:`resolve`.
    """
    rules.check_host(profile, host)
    runners = rules.rank_runners(profile, host)
    variants: list[tuple[RunnerRef, bool]] = [(runner, False) for runner in runners]
    if "dxvk" in rules.select_layers(profile, host, False):
        variants.insert(min(len(variants), MAX_PLANS - 1), (runners[0], True))
    plans: list[RuntimePlan] = []
    next_id: str | None = None
    for runner, force_wined3d in reversed(variants[:MAX_PLANS]):
        plan = _build(profile, host, runner, force_wined3d)
        plan = replace(plan, fallback_plan_id=next_id)
        next_id = plan.plan_id
        plans.append(plan)
    return tuple(reversed(plans))


def _build(
    profile: AppProfile, host: HostCapabilities, runner: RunnerRef, force_wined3d: bool
) -> RuntimePlan:
    actions: dict[str, PrefixAction] = {}
    decisions: list[Decision] = []
    env: dict[str, str] = {}
    dedicated_reasons: list[str] = []

    def decide(key: str, value: str, reason: str) -> None:
        decisions.append(Decision(key, value, reason))

    def act(action: PrefixAction, value: str, reason: str) -> None:
        if action.id not in actions:
            actions[action.id] = action
            decide(action.id, value, reason)

    def component(name: str, reason: str, *, reversible: bool = True) -> None:
        act(
            PrefixAction(f"component:{name}", "component", {"name": name}, reversible),
            name,
            reason,
        )

    state = "installed" if runner.path is not None else "needs to be downloaded"
    decide(
        "runner",
        f"{runner.kind.value} {runner.version}",
        f"Preferred available runtime for this kind of application ({state}).",
    )

    apis = set(profile.graphics)
    legacy = profile.arch is Arch.X86 and bool(
        apis.intersection((GraphicsApi.DDRAW, GraphicsApi.D3D8))
    )
    winver = "winxp" if legacy else "win10"
    act(
        PrefixAction(f"winver:{winver}", "winver", {"version": winver}),
        winver,
        "Older 32-bit graphics APIs suggest a legacy title."
        if legacy
        else "Default Windows version.",
    )
    decide("winver", winver, "Windows version reported to the application.")
    if legacy:
        dedicated_reasons.append("it needs a legacy Windows version")

    for version in sorted(set(profile.needs_vcredist)):
        name = rules.VCREDIST.get(version)
        if name:
            component(name, f"The application needs Visual C++ {version}.")
        else:
            decide(f"skipped.vcredist.{version}", "skipped", "No known component for this version.")

    for version in sorted(set(profile.needs_dotnet)):
        framework = rules.DOTNET_FRAMEWORK.get(version)
        name = framework or rules.DOTNET_DESKTOP.get(version)
        if name:
            component(name, f"The application needs .NET {version}.", reversible=not framework)
            if framework:
                dedicated_reasons.append(".NET Framework changes the whole prefix")
        else:
            decide(f"skipped.dotnet.{version}", "skipped", "No known component for this version.")

    layers = rules.select_layers(profile, host, force_wined3d)
    if layers:
        why = (
            "Retry using WineD3D instead of DXVK."
            if force_wined3d
            else "Chosen from the detected graphics APIs and the host's Vulkan support."
        )
        decide("d3d_layer", ",".join(layers), why)

    wined3d_for_dx = "dxvk" not in layers and bool(apis.intersection(rules.DXVK_APIS))
    if runner.kind is RunnerKind.PROTON_GE:
        if wined3d_for_dx:
            env["PROTON_USE_WINED3D"] = "1"
            decide("env.PROTON_USE_WINED3D", "1", "DXVK is not used for this plan.")
    else:
        dlls: set[str] = set()
        if "dxvk" in layers:
            component("dxvk", "Translates Direct3D 8-11 to Vulkan.")
            for api in apis.intersection(rules.DXVK_APIS):
                dlls.update(rules.DXVK_DLLS[api])
        if "vkd3d-proton" in layers:
            component("vkd3d", "Translates Direct3D 12 to Vulkan.")
            dlls.update(rules.VKD3D_DLLS)
        for dll in sorted(dlls):
            act(
                PrefixAction(
                    f"dll_override:{dll}=native", "dll_override", {"dll": dll, "mode": "native"}
                ),
                "native",
                "Required so the translation layer is loaded.",
            )
        if wined3d_for_dx:
            dedicated_reasons.append("WineD3D must not inherit DXVK overrides")

    for detection in sorted(profile.detections, key=lambda d: d.key):
        if detection.key.startswith("anticheat."):
            decide(
                f"warning.{detection.key}",
                "unverified",
                "Anti-cheat was detected; the application may not run. Windex does not bypass it.",
            )
    if profile.compat_entry is not None:
        decide(
            "compat_entry",
            profile.compat_entry,
            "A compatibility entry matched, but its overrides are not applied by this resolver.",
        )

    dedicated = bool(dedicated_reasons)
    shared = "win32-legacy" if profile.arch is Arch.X86 else "win64-default"
    prefix_class = "dedicated" if dedicated else shared
    decide(
        "prefix_class",
        prefix_class,
        "Separate prefix because " + "; ".join(sorted(set(dedicated_reasons))) + "."
        if dedicated
        else "Shared prefix for this architecture.",
    )

    plan = RuntimePlan(
        plan_id="",
        runner=runner,
        prefix_class=prefix_class,
        dedicated_prefix=dedicated,
        d3d_layers=tuple(layers),
        prefix_actions=tuple(actions.values()),
        env=env,
        launch_args=(),
        decisions=tuple(decisions),
        fallback_plan_id=None,
        resolver_version=RESOLVER_VERSION,
    )
    return replace(plan, plan_id=_plan_id(profile.app_id, plan))


def _plan_id(app_id: str, plan: RuntimePlan) -> str:
    payload = json.dumps([app_id, asdict(plan)], sort_keys=True, default=str)
    return "plan-" + hashlib.sha256(payload.encode()).hexdigest()[:16]
