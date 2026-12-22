"""The endpoints, a module per subject. Each checks its request, asks the module that knows, and shapes the answer; none
decides anything itself. They are plain functions, so FastAPI runs each in a thread and none holds up the event loop."""
