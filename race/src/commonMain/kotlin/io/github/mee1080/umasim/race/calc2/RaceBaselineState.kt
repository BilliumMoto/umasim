package io.github.mee1080.umasim.race.calc2

import kotlinx.serialization.Serializable
import kotlin.random.Random

@Serializable
data class BaselineControlDraw(val start: Double, val continuation: Double, val previousCount: Int)

@Serializable
data class BaselineLaneFrame(
    val frame: Int,
    val startPosition: Double,
    val position: Double,
    val phase: Int,
    val speed: Double,
    val targetSpeed: Double,
    val sp: Double,
    val positionKeep: String,
    val currentLane: Double,
    val targetLane: Double,
    val laneChangeSpeed: Double,
    val extraMoveLane: Double,
    val explicitLaneChangeSpeed: Double,
    val fixLane: Boolean,
    val overtake: Int,
    val blockedSide: Int,
    val updateControls: Boolean,
    val overtakeDraw: BaselineControlDraw?,
    val blockedSideDraw: BaselineControlDraw?,
    val extraMoveLaneDraw: Double? = null,
)

class RaceBaselineStateRecorder(
    private val frameRange: IntRange,
    alternateSeed: Long,
) {
    private val alternate = Random(alternateSeed)
    private var control: String? = null
    private var overtakeDraw: BaselineControlDraw? = null
    private var sideDraw: BaselineControlDraw? = null
    private var recording = false
    private val recordedFrames = mutableListOf<BaselineLaneFrame>()

    val frames: List<BaselineLaneFrame> get() = recordedFrames
    var modifiedPower: Int = 0
        private set
    var gateNumber: Int = 0
        private set

    internal fun start(gate: Int, power: Int) {
        check(gateNumber == 0) { "Use a fresh baseline recorder for each race" }
        gateNumber = gate
        modifiedPower = power
    }

    internal fun beginFrame(frame: Int) {
        recording = frame in frameRange
        control = null
        overtakeDraw = null
        sideDraw = null
    }

    internal fun beginControl(name: String?) {
        control = name
    }

    internal fun controlDraw(previousCount: Int): Double {
        val actual = Random.nextDouble()
        if (control == "overtake" || control == "blocked_side") {
            // Advance the independent stream before the window as well so the window only limits output.
            val unused = alternate.nextDouble()
            if (recording) {
                val draw = if (previousCount != 0) {
                    BaselineControlDraw(unused, actual, previousCount)
                } else {
                    BaselineControlDraw(actual, unused, previousCount)
                }
                if (control == "overtake") overtakeDraw = draw else sideDraw = draw
            }
        }
        return actual
    }

    internal fun recordExtraMoveLaneDraw(draw: Double) {
        if (!recording) return
        val last = recordedFrames.lastIndex
        recordedFrames[last] = recordedFrames[last].copy(extraMoveLaneDraw = draw)
    }

    internal fun record(state: RaceState, updateControls: Boolean) {
        if (!recording) return
        val s = state.simulation
        val targetSpeed = state.targetSpeed
        require(targetSpeed.isFinite()) {
            "Baseline export encountered non-finite target speed at frame ${s.frameElapsed} (modified power: $modifiedPower)"
        }
        recordedFrames += BaselineLaneFrame(
            frame = s.frameElapsed,
            startPosition = s.startPosition,
            position = s.position,
            phase = state.currentPhase,
            speed = s.totalSpeed,
            targetSpeed = targetSpeed,
            sp = s.sp,
            positionKeep = s.positionKeepState.name,
            currentLane = s.currentLane,
            targetLane = s.targetLane,
            laneChangeSpeed = s.laneChangeSpeed,
            extraMoveLane = s.extraMoveLane,
            explicitLaneChangeSpeed = s.operatingSkills.sumOf { it.laneChangeSpeed },
            fixLane = s.operatingSkills.any { it.fixLane },
            overtake = s.specialState.getValue("overtake"),
            blockedSide = s.specialState.getValue("blocked_side"),
            updateControls = updateControls,
            overtakeDraw = overtakeDraw,
            blockedSideDraw = sideDraw,
        )
    }
}
