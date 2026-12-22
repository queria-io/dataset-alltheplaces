"""施設の状態の履歴。前のビルドまでの履歴（stg_place_history）に、今回の place の状態を足す（pipelines/history.py）。
時刻は今回の実行の開始時刻。place に前の実行の行を残しているスパイダーは、その行が今の状態に入るので閉じない"""

from pipelines import history


def model(dbt, session):
    dbt.config(materialized="table")
    previous = dbt.ref("stg_place_history")  # noqa: F841 （SQL から名前で読む）
    place = dbt.ref("place")  # noqa: F841
    current = session.sql(history.current_sql("place"))  # noqa: F841
    run_id = session.sql("select max(run_id) from place").fetchall()[0][0]
    at = f"timestamptz '{history.run_time(run_id).isoformat()}'"
    return session.sql(
        f"select * from ({history.step_sql('previous', 'current', at)}) order by place_id, valid_from"
    )
