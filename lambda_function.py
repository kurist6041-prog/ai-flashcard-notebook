from awsgi import response

from app import create_app


app = create_app()


def handler(event, context):
    return response(app, event, context)
