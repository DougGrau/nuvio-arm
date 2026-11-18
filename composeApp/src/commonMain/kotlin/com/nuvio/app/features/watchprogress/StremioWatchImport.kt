package com.nuvio.app.features.watchprogress

import com.nuvio.app.features.profiles.ProfileRepository
import com.nuvio.app.features.watched.WatchedItem
import kotlinx.atomicfu.atomic
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
internal data class StremioResumePoint(
    val id: String,
    val videoId: String,
    val updatedAtMs: Long,
    val positionMs: Long,
    val durationMs: Long,
) {
    fun matches(entry: WatchProgressEntry): Boolean =
        id == entry.parentMetaId && videoId == entry.videoId &&
            updatedAtMs == entry.lastUpdatedEpochMs && positionMs == entry.lastPositionMs &&
            durationMs == entry.durationMs
}

@Serializable
internal data class StremioRelease(
    val id: String,
    val videoId: String,
    val name: String,
    val poster: String? = null,
    val season: Int,
    val episode: Int,
    val episodeTitle: String? = null,
    val released: String,
    val releasedMs: Long,
)

@Serializable
internal data class StremioWatchState(
    val resumePoints: List<StremioResumePoint> = emptyList(),
    val releases: List<StremioRelease> = emptyList(),
) {
    fun releaseItems(
        progress: List<WatchProgressEntry>,
        watched: List<WatchedItem>,
        dismissed: Set<String>,
    ): Map<String, Pair<Long, ContinueWatchingItem>> = releases.mapNotNull { release ->
        val alreadyWatched = watched.any {
            it.id == release.id && it.season == release.season && it.episode == release.episode
        }
        if (release.id in dismissed || alreadyWatched || progress.any { it.parentMetaId == release.id }) {
            return@mapNotNull null
        }
        val item = ContinueWatchingItem(
            parentMetaId = release.id, parentMetaType = "series", videoId = release.videoId,
            title = release.name, subtitle = buildContinueWatchingEpisodeSubtitle(release.season, release.episode, release.episodeTitle),
            imageUrl = release.poster, poster = release.poster, seasonNumber = release.season,
            episodeNumber = release.episode, episodeTitle = release.episodeTitle, released = release.released,
            isNextUp = true, isReleaseAlert = true, isNewSeasonRelease = release.episode == 1,
            resumePositionMs = 0L, durationMs = 0L, progressFraction = 0f,
        )
        release.id to (release.releasedMs to item)
    }.toMap()
}

internal object StremioWatchImport {
    private data class Cached(val userId: String, val profileId: Int, val state: StremioWatchState?)
    private val cache = atomic<Cached?>(null)
    private val json = Json { ignoreUnknownKeys = true }

    fun forActiveProfile(): StremioWatchState? {
        val profile = ProfileRepository.state.value.activeProfile ?: return null
        if (profile.userId.isBlank()) return null
        cache.value?.let { if (it.userId == profile.userId && it.profileId == profile.profileIndex) return it.state }
        val state = WatchProgressStorage.loadStremioImport(profile.userId, profile.profileIndex)?.let {
            runCatching { json.decodeFromString<StremioWatchState>(it) }.getOrNull()
        }
        cache.value = Cached(profile.userId, profile.profileIndex, state)
        return state
    }

    fun isOriginalResumePoint(entry: WatchProgressEntry): Boolean =
        entry.source == WatchProgressSourceLocal && forActiveProfile()?.resumePoints?.any { it.matches(entry) } == true
}
