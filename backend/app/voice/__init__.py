"""
Voice interface layer (STT + TTS) for GUC Friend.

Voice is an *interface* over the existing text pipeline, never a
separate assistant:

    audio -> STT -> transcript -> EXISTING /ask pipeline -> answer text -> TTS -> audio

The STT endpoint returns text; the frontend then sends that text
through the unchanged /ask(/stream) route. The TTS endpoint speaks an
already-generated answer without altering it. Nothing here imports or
touches app.ai.orchestrator.
"""
