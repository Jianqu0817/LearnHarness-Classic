"""Keep the spawned worker free of LLM providers and SymPy out of desktop startup."""

import multiprocessing

_TIMEOUT_SECONDS = 8


def _worker(output, args: dict) -> None:
    from ._math_engine import MathError, compute

    try:
        result = compute(**args)
    except MathError as error:
        result = {"ok": False, "error": str(error)}
    except Exception:
        result = {"ok": False, "error": "无法核验这个表达式，请拆分或改写。"}
    output.send(result)
    output.close()


def run_calculation(args: dict) -> dict:
    # The Windows release launcher calls freeze_support() before starting the UI.
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    with reader, writer:
        process = context.Process(target=_worker, args=(writer, args))
        process.start()
        writer.close()
        try:
            if not reader.poll(_TIMEOUT_SECONDS):
                return {"ok": False, "error": "计算超时，请将表达式拆成较小的步骤。"}
            return reader.recv()
        finally:
            process.join(0.1)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
