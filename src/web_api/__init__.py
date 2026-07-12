"""Internal HTTP service exposing pipeline functionality to the Next.js web layer.

All Gemini calls flow through src.gemini.client.GeminiClient, the same client
pipeline workers use. The service binds to localhost only; the Next.js routes
proxy to it. No public exposure.
"""
